import argparse
import logging
import random
import uuid
import numpy as np
from transformers import pipeline
from diffusers import DiffusionPipeline, StableDiffusionPipeline, StableDiffusionControlNetPipeline, ControlNetModel, UniPCMultistepScheduler
from diffusers.utils import load_image
from diffusers import DiffusionPipeline, DPMSolverMultistepScheduler
from diffusers.utils import export_to_video
from transformers import SpeechT5Processor, SpeechT5ForTextToSpeech, SpeechT5HifiGan, SpeechT5ForSpeechToSpeech
from transformers import BlipProcessor, BlipForConditionalGeneration
from transformers import TrOCRProcessor, VisionEncoderDecoderModel, ViTImageProcessor, AutoTokenizer
from datasets import load_dataset
from PIL import Image
import flask
from flask import request, jsonify
import waitress
from flask_cors import CORS
import io
from torchvision import transforms
import torch
import torchaudio
from speechbrain.pretrained import WaveformEnhancement
import joblib
from transformers import AutoImageProcessor, TimesformerForVideoClassification
from transformers import MaskFormerFeatureExtractor, MaskFormerForInstanceSegmentation, AutoFeatureExtractor
from controlnet_aux import OpenposeDetector, MLSDdetector, HEDdetector, CannyDetector, MidasDetector
from controlnet_aux.open_pose.body import Body
from controlnet_aux.mlsd.models.mbv2_mlsd_large import MobileV2_MLSD_Large
from controlnet_aux.hed import Network
from transformers import DPTForDepthEstimation, DPTFeatureExtractor
import warnings
import time
from espnet2.bin.tts_inference import Text2Speech
import soundfile as sf
from asteroid.models import BaseModel
import traceback
import os
import yaml
import inspect
import shutil
import subprocess
import threading
from lazy_models import ModelDirs, ModelRegistry, ModelCache

warnings.filterwarnings("ignore")

parser = argparse.ArgumentParser()
parser.add_argument("--config", type=str, default="configs/config.default.yaml")
args = parser.parse_args()

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.setLevel(logging.INFO)
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

config = yaml.load(open(args.config, "r"), Loader=yaml.FullLoader)

# host = config["local_inference_endpoint"]["host"]
port = config["local_inference_endpoint"]["port"]

local_deployment = config["local_deployment"]
device = config.get("device", "cuda:0") 

PROXY = None
if config["proxy"]:
    PROXY = {
        "https": config["proxy"],
    }

app = flask.Flask(__name__)
CORS(app)

start = time.time()

# --- Local expert models, loaded on demand (see lazy_models.py) ----------------------
# models_dirs: folders searched in order, e.g. [D:/jarvis-models (SSD), E:/jarvis-models (HDD)].
lazy_config = config.get("lazy_loading") or {}
MODEL_DIRS = ModelDirs(config.get("models_dirs") or ["models"])
M = MODEL_DIRS.find
fp16 = torch.float16


def diffusers_fp16(cls, path, **kwargs):
    """Load fp16 weights; use the fp16 variant files when the folder has them."""
    try:
        return cls.from_pretrained(path, torch_dtype=fp16, variant="fp16", **kwargs)
    except (ValueError, OSError, EnvironmentError):
        return cls.from_pretrained(path, torch_dtype=fp16, **kwargs)


def sd_components(pipeline_class, sd):
    """Stable Diffusion parts reused by another pipeline class, without loading them again."""
    accepted = inspect.signature(pipeline_class.__init__).parameters
    return {k: v for k, v in sd.components.items() if k in accepted}


def register_models(local_deployment):
    registry = ModelRegistry()
    sd_path = "runwayml/stable-diffusion-v1-5"
    controlnet_ckpts = "lllyasviel/ControlNet/annotator/ckpts"

    if local_deployment in ["full", "standard", "minimal"]:
        registry.add_shared("sd15", lambda: diffusers_fp16(StableDiffusionPipeline, M(sd_path)), size_gb=2.7)
        registry.add_shared("hed", lambda: Network(M(f"{controlnet_ckpts}/network-bsds500.pth")), size_gb=0.1)

        registry.add(sd_path, lambda: {
            "model": StableDiffusionPipeline(**sd_components(StableDiffusionPipeline, CACHE.get_shared("sd15"))),
            "device": device,
        }, size_gb=0.0, files=[sd_path], shared=["sd15"])

        def controlnet_loader(name):
            def load():
                control = ControlNetModel.from_pretrained(M(f"lllyasviel/sd-controlnet-{name}"), torch_dtype=fp16)
                pipe = StableDiffusionControlNetPipeline(
                    **sd_components(StableDiffusionControlNetPipeline, CACHE.get_shared("sd15")), controlnet=control)
                return {"control": control, "model": pipe, "device": device}
            return load
        for name in ["canny", "depth", "hed", "mlsd", "openpose", "scribble", "seg"]:
            registry.add(f"lllyasviel/sd-controlnet-{name}", controlnet_loader(name), size_gb=0.75,
                         files=[sd_path, f"lllyasviel/sd-controlnet-{name}"], shared=["sd15"])

        def mlsd_control_network():
            model = MobileV2_MLSD_Large()
            model.load_state_dict(torch.load(M(f"{controlnet_ckpts}/mlsd_large_512_fp32.pth"), map_location="cpu"), strict=True)
            return MLSDdetector(model)
        registry.add("openpose-control", lambda: {"model": OpenposeDetector(Body(M(f"{controlnet_ckpts}/body_pose_model.pth")))},
                     size_gb=0.2, files=[f"{controlnet_ckpts}/body_pose_model.pth"])
        registry.add("mlsd-control", lambda: {"model": mlsd_control_network()}, size_gb=0.05,
                     files=[f"{controlnet_ckpts}/mlsd_large_512_fp32.pth"])
        for name in ["hed-control", "scribble-control"]:
            registry.add(name, lambda: {"model": HEDdetector(CACHE.get_shared("hed"))}, size_gb=0.0,
                         files=[f"{controlnet_ckpts}/network-bsds500.pth"], shared=["hed"])
        registry.add("midas-control", lambda: {"model": MidasDetector(model_path=M(f"{controlnet_ckpts}/dpt_hybrid-midas-501f0c75.pt"))},
                     size_gb=0.5, files=[f"{controlnet_ckpts}/dpt_hybrid-midas-501f0c75.pt"])
        registry.add("canny-control", lambda: {"model": CannyDetector()}, size_gb=0.0)

    if local_deployment in ["full", "standard"]:
        def hf_pipeline(task, model_id):
            return lambda: {"model": pipeline(task=task, model=M(model_id)), "device": device}
        for model_id, task, size in [
            ("openai/whisper-base", "automatic-speech-recognition", 0.3),
            ("microsoft/speecht5_asr", "automatic-speech-recognition", 0.6),
            ("Intel/dpt-large", "depth-estimation", 1.4),
            ("facebook/detr-resnet-50-panoptic", "image-segmentation", 0.2),
            ("facebook/detr-resnet-101", "object-detection", 0.25),
            ("google/owlvit-base-patch32", "zero-shot-object-detection", 0.6),
            ("impira/layoutlm-document-qa", "document-question-answering", 0.5),
            ("ydshieh/vit-gpt2-coco-en", "image-to-text", 1.0),
            ("dandelin/vilt-b32-finetuned-vqa", "visual-question-answering", 0.5),
        ]:
            registry.add(model_id, hf_pipeline(task, model_id), size_gb=size, files=[model_id])

    if local_deployment in ["full"]:
        captioning = "nlpconnect/vit-gpt2-image-captioning"
        registry.add(captioning, lambda: {
            "model": VisionEncoderDecoderModel.from_pretrained(M(captioning)),
            "feature_extractor": ViTImageProcessor.from_pretrained(M(captioning)),
            "tokenizer": AutoTokenizer.from_pretrained(M(captioning)),
            "device": device,
        }, size_gb=1.0, files=[captioning])
        registry.add("damo-vilab/text-to-video-ms-1.7b", lambda: {
            "model": diffusers_fp16(DiffusionPipeline, M("damo-vilab/text-to-video-ms-1.7b")),
            "device": device,
        }, size_gb=3.6, files=["damo-vilab/text-to-video-ms-1.7b"])
        registry.add("JorisCos/DCCRNet_Libri1Mix_enhsingle_16k", lambda: {
            "model": BaseModel.from_pretrained("JorisCos/DCCRNet_Libri1Mix_enhsingle_16k"), "device": device,
        }, size_gb=0.05)
        registry.add("espnet/kan-bayashi_ljspeech_vits", lambda: {
            "model": Text2Speech.from_pretrained("espnet/kan-bayashi_ljspeech_vits"), "device": device,
        }, size_gb=0.4)
        registry.add("lambdalabs/sd-image-variations-diffusers", lambda: {
            "model": diffusers_fp16(DiffusionPipeline, M("lambdalabs/sd-image-variations-diffusers")),
            "device": device,
        }, size_gb=2.4, files=["lambdalabs/sd-image-variations-diffusers"])
        registry.add("microsoft/speecht5_vc", lambda: {
            "processor": SpeechT5Processor.from_pretrained(M("microsoft/speecht5_vc")),
            "model": SpeechT5ForSpeechToSpeech.from_pretrained(M("microsoft/speecht5_vc")),
            "vocoder": SpeechT5HifiGan.from_pretrained(M("microsoft/speecht5_hifigan")),
            "embeddings_dataset": load_dataset(M("Matthijs/cmu-arctic-xvectors"), split="validation"),
            "device": device,
        }, size_gb=0.8, files=["microsoft/speecht5_vc", "microsoft/speecht5_hifigan", "Matthijs/cmu-arctic-xvectors"])
        registry.add("facebook/maskformer-swin-base-coco", lambda: {
            "feature_extractor": MaskFormerFeatureExtractor.from_pretrained(M("facebook/maskformer-swin-base-coco")),
            "model": MaskFormerForInstanceSegmentation.from_pretrained(M("facebook/maskformer-swin-base-coco")),
            "device": device,
        }, size_gb=0.4, files=["facebook/maskformer-swin-base-coco"])
        registry.add("Intel/dpt-hybrid-midas", lambda: {
            "model": DPTForDepthEstimation.from_pretrained(M("Intel/dpt-hybrid-midas"), low_cpu_mem_usage=True),
            "feature_extractor": DPTFeatureExtractor.from_pretrained(M("Intel/dpt-hybrid-midas")),
            "device": device,
        }, size_gb=0.5, files=["Intel/dpt-hybrid-midas"])
    return registry


REGISTRY = register_models(local_deployment)
CACHE = ModelCache(REGISTRY, MODEL_DIRS,
                   max_ram_gb=lazy_config.get("max_ram_gb", 6),
                   idle_unload_minutes=lazy_config.get("idle_unload_minutes", 10),
                   min_free_ram_gb=lazy_config.get("min_free_ram_gb", 1.5),
                   logger=logger)
if lazy_config.get("enabled", True):
    CACHE.start_idle_watcher()
    for model_id in lazy_config.get("preload") or []:  # optional: models to load at start
        if CACHE.available(model_id):
            CACHE.get(model_id)
else:  # the original behaviour: load every downloaded model at start
    CACHE.max_ram_gb = float("inf")
    CACHE.idle_seconds = 0
    for model_id in REGISTRY.loaders:
        if CACHE.available(model_id):
            CACHE.get(model_id)
USE_LOCKS = {model_id: threading.Lock() for model_id in REGISTRY.loaders}
GPU_LOCK = threading.Lock()

end = time.time()
during = end - start

available = [m for m in REGISTRY.loaders if CACHE.available(m)]
print(f"[ ready ] {during:.1f}s, {len(available)} of {len(REGISTRY.loaders)} models downloaded, loaded on demand")


@app.route('/running', methods=['GET'])
def running():
    return jsonify({"running": True})

@app.route('/status/<path:model_id>', methods=['GET'])
def status(model_id):
    # "loaded" means available: downloaded and loadable on demand.
    if CACHE.available(model_id):
        print(f"[ check {model_id} ] success")
        return jsonify({"loaded": True})
    else:
        print(f"[ check {model_id} ] failed")
        return jsonify({"loaded": False})

def watch_game_mode(every_seconds=10):
    """Jarvis' game mode (modes/signal.py): the game gets the GPU and RAM, so loaded expert
    models are unloaded and no model runs until the game ends (Jarvis runs tasks online)."""
    try:
        from modes.signal import game_active
    except ImportError as e:
        print(f"[ game mode watcher ] off: {e}")
        return
    def watch():
        while True:
            try:
                if game_active():
                    for model_id in list(CACHE.status()["loaded"]):
                        if not CACHE.loaded.get(model_id, {}).get("using"):
                            CACHE.unload(model_id, "game mode")
            except Exception as e:  # never let the watcher die
                print(f"[ game mode watcher ] {e}")
            time.sleep(every_seconds)
    threading.Thread(target=watch, daemon=True).start()

watch_game_mode()

def game_mode_on():
    try:
        from modes.signal import game_active
        return game_active()
    except ImportError:
        return False

@app.route('/models/<path:model_id>', methods=['POST'])
def models(model_id):
    if model_id not in USE_LOCKS:
        return jsonify({"error": {"message": "model not found"}})
    if game_mode_on():
        return jsonify({"error": {"message": "Game mode is on: local expert models wait until the game ends."}})
    with USE_LOCKS[model_id]:  # one request per model at a time
        try:
            entry = CACHE.get(model_id, mark_using=True)
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": {"message": f"Could not load {model_id}: {e}"}})
        try:
            with GPU_LOCK:  # one model on the GPU at a time (8 GB VRAM; SD parts are shared)
                return run_model(model_id, entry)
        finally:
            CACHE.done(model_id)

@app.route('/loaded', methods=['GET'])
def loaded():
    return jsonify(CACHE.status())

def run_model(model_id, entry):
    pipes = {model_id: entry}
    print(f"[ inference {model_id} ] start")

    start = time.time()

    pipe = pipes[model_id]["model"]
    
    if "device" in pipes[model_id]:
        try:
            pipe.to(pipes[model_id]["device"])
        except:
            pipe.device = torch.device(pipes[model_id]["device"])
            pipe.model.to(pipes[model_id]["device"])
    
    result = None
    try:
        # text to video
        if model_id == "damo-vilab/text-to-video-ms-1.7b":
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config)
            # pipe.enable_model_cpu_offload()
            prompt = request.get_json()["text"]
            video_frames = pipe(prompt, num_inference_steps=50, num_frames=40).frames
            video_path = export_to_video(video_frames)
            file_name = str(uuid.uuid4())[:4]
            ffmpeg = shutil.which("ffmpeg") or "/usr/local/bin/ffmpeg"
            if os.path.exists(ffmpeg):
                subprocess.run([ffmpeg, "-y", "-i", video_path, "-vcodec", "libx264", f"public/videos/{file_name}.mp4"], check=True)
            else:  # no ffmpeg: keep the video as exported
                shutil.copy(video_path, f"public/videos/{file_name}.mp4")
            result = {"path": f"/videos/{file_name}.mp4"}

        # controlnet
        if model_id.startswith("lllyasviel/sd-controlnet-"):
            pipe.controlnet.to('cpu')
            pipe.controlnet = pipes[model_id]["control"].to(pipes[model_id]["device"])
            pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config)
            control_image = load_image(request.get_json()["img_url"])
            # generator = torch.manual_seed(66)
            out_image: Image = pipe(request.get_json()["text"], num_inference_steps=20, image=control_image).images[0]
            file_name = str(uuid.uuid4())[:4]
            out_image.save(f"public/images/{file_name}.png")
            result = {"path": f"/images/{file_name}.png"}

        if model_id.endswith("-control"):
            image = load_image(request.get_json()["img_url"])
            if "scribble" in model_id:
                control = pipe(image, scribble = True)
            elif "canny" in model_id:
                control = pipe(image, low_threshold=100, high_threshold=200)
            else:
                control = pipe(image)
            file_name = str(uuid.uuid4())[:4]
            control.save(f"public/images/{file_name}.png")
            result = {"path": f"/images/{file_name}.png"}

        # image to image
        if model_id == "lambdalabs/sd-image-variations-diffusers":
            im = load_image(request.get_json()["img_url"])
            file_name = str(uuid.uuid4())[:4]
            with open(f"public/images/{file_name}.png", "wb") as f:
                f.write(request.data)
            tform = transforms.Compose([
                transforms.ToTensor(),
                transforms.Resize(
                    (224, 224),
                    interpolation=transforms.InterpolationMode.BICUBIC,
                    antialias=False,
                    ),
                transforms.Normalize(
                [0.48145466, 0.4578275, 0.40821073],
                [0.26862954, 0.26130258, 0.27577711]),
            ])
            inp = tform(im).to(pipes[model_id]["device"]).unsqueeze(0)
            out = pipe(inp, guidance_scale=3)
            out["images"][0].save(f"public/images/{file_name}.jpg")
            result = {"path": f"/images/{file_name}.jpg"}

        # image to text
        if model_id == "Salesforce/blip-image-captioning-large":
            raw_image = load_image(request.get_json()["img_url"]).convert('RGB')
            text = request.get_json()["text"]
            inputs = pipes[model_id]["processor"](raw_image, return_tensors="pt").to(pipes[model_id]["device"])
            out = pipe.generate(**inputs)
            caption = pipes[model_id]["processor"].decode(out[0], skip_special_tokens=True)
            result = {"generated text": caption}
        if model_id == "ydshieh/vit-gpt2-coco-en":
            img_url = request.get_json()["img_url"]
            generated_text = pipe(img_url)[0]['generated_text']
            result = {"generated text": generated_text}
        if model_id == "nlpconnect/vit-gpt2-image-captioning":
            image = load_image(request.get_json()["img_url"]).convert("RGB")
            pixel_values = pipes[model_id]["feature_extractor"](images=image, return_tensors="pt").pixel_values
            pixel_values = pixel_values.to(pipes[model_id]["device"])
            generated_ids = pipe.generate(pixel_values, **{"max_length": 200, "num_beams": 1})
            generated_text = pipes[model_id]["tokenizer"].batch_decode(generated_ids, skip_special_tokens=True)[0]
            result = {"generated text": generated_text}
        # image to text: OCR
        if model_id == "microsoft/trocr-base-printed" or  model_id == "microsoft/trocr-base-handwritten":
            image = load_image(request.get_json()["img_url"]).convert("RGB")
            pixel_values = pipes[model_id]["processor"](image, return_tensors="pt").pixel_values
            pixel_values = pixel_values.to(pipes[model_id]["device"])
            generated_ids = pipe.generate(pixel_values)
            generated_text = pipes[model_id]["processor"].batch_decode(generated_ids, skip_special_tokens=True)[0]
            result = {"generated text": generated_text}

        # text to image
        if model_id == "runwayml/stable-diffusion-v1-5":
            file_name = str(uuid.uuid4())[:4]
            text = request.get_json()["text"]
            out = pipe(prompt=text)
            out["images"][0].save(f"public/images/{file_name}.jpg")
            result = {"path": f"/images/{file_name}.jpg"}

        # object detection
        if model_id == "google/owlvit-base-patch32" or model_id == "facebook/detr-resnet-101":
            img_url = request.get_json()["img_url"]
            open_types = ["cat", "couch", "person", "car", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird"]
            result = pipe(img_url, candidate_labels=open_types)
        
        # VQA
        if model_id == "dandelin/vilt-b32-finetuned-vqa":
            question = request.get_json()["text"]
            img_url = request.get_json()["img_url"]
            result = pipe(question=question, image=img_url)
        
        #DQA
        if model_id == "impira/layoutlm-document-qa":
            question = request.get_json()["text"]
            img_url = request.get_json()["img_url"]
            result = pipe(img_url, question)

        # depth-estimation
        if model_id == "Intel/dpt-large":
            output = pipe(request.get_json()["img_url"])
            image = output['depth']
            name = str(uuid.uuid4())[:4]
            image.save(f"public/images/{name}.jpg")
            result = {"path": f"/images/{name}.jpg"}

        if model_id == "Intel/dpt-hybrid-midas" and model_id == "Intel/dpt-large":
            image = load_image(request.get_json()["img_url"])
            inputs = pipes[model_id]["feature_extractor"](images=image, return_tensors="pt")
            with torch.no_grad():
                outputs = pipe(**inputs)
                predicted_depth = outputs.predicted_depth
            prediction = torch.nn.functional.interpolate(
                predicted_depth.unsqueeze(1),
                size=image.size[::-1],
                mode="bicubic",
                align_corners=False,
            )
            output = prediction.squeeze().cpu().numpy()
            formatted = (output * 255 / np.max(output)).astype("uint8")
            image = Image.fromarray(formatted)
            name = str(uuid.uuid4())[:4]
            image.save(f"public/images/{name}.jpg")
            result = {"path": f"/images/{name}.jpg"}

        # TTS
        if model_id == "espnet/kan-bayashi_ljspeech_vits":
            text = request.get_json()["text"]
            wav = pipe(text)["wav"]
            name = str(uuid.uuid4())[:4]
            sf.write(f"public/audios/{name}.wav", wav.cpu().numpy(), pipe.fs, "PCM_16")
            result = {"path": f"/audios/{name}.wav"}

        if model_id == "microsoft/speecht5_tts":
            text = request.get_json()["text"]
            inputs = pipes[model_id]["processor"](text=text, return_tensors="pt")
            embeddings_dataset = pipes[model_id]["embeddings_dataset"]
            speaker_embeddings = torch.tensor(embeddings_dataset[7306]["xvector"]).unsqueeze(0).to(pipes[model_id]["device"])
            pipes[model_id]["vocoder"].to(pipes[model_id]["device"])
            speech = pipe.generate_speech(inputs["input_ids"].to(pipes[model_id]["device"]), speaker_embeddings, vocoder=pipes[model_id]["vocoder"])
            name = str(uuid.uuid4())[:4]
            sf.write(f"public/audios/{name}.wav", speech.cpu().numpy(), samplerate=16000)
            result = {"path": f"/audios/{name}.wav"}

        # ASR
        if model_id == "openai/whisper-base" or model_id == "microsoft/speecht5_asr":
            audio_url = request.get_json()["audio_url"]
            result = { "text": pipe(audio_url)["text"]}

        # audio to audio
        if model_id == "JorisCos/DCCRNet_Libri1Mix_enhsingle_16k":
            audio_url = request.get_json()["audio_url"]
            wav, sr = torchaudio.load(audio_url)
            with torch.no_grad():
                result_wav = pipe(wav.to(pipes[model_id]["device"]))
            name = str(uuid.uuid4())[:4]
            sf.write(f"public/audios/{name}.wav", result_wav.cpu().squeeze().numpy(), sr)
            result = {"path": f"/audios/{name}.wav"}
        
        if model_id == "microsoft/speecht5_vc":
            audio_url = request.get_json()["audio_url"]
            wav, sr = torchaudio.load(audio_url)
            inputs = pipes[model_id]["processor"](audio=wav, sampling_rate=sr, return_tensors="pt")
            embeddings_dataset = pipes[model_id]["embeddings_dataset"]
            speaker_embeddings = torch.tensor(embeddings_dataset[7306]["xvector"]).unsqueeze(0)
            pipes[model_id]["vocoder"].to(pipes[model_id]["device"])
            speech = pipe.generate_speech(inputs["input_ids"].to(pipes[model_id]["device"]), speaker_embeddings, vocoder=pipes[model_id]["vocoder"])
            name = str(uuid.uuid4())[:4]
            sf.write(f"public/audios/{name}.wav", speech.cpu().numpy(), samplerate=16000)
            result = {"path": f"/audios/{name}.wav"}
        
        # segmentation
        if model_id == "facebook/detr-resnet-50-panoptic":
            result = []
            segments = pipe(request.get_json()["img_url"])
            image = load_image(request.get_json()["img_url"])

            colors = []
            for i in range(len(segments)):
                colors.append((random.randint(100, 255), random.randint(100, 255), random.randint(100, 255), 50))

            for segment in segments:
                mask = segment["mask"]
                mask = mask.convert('L')
                layer = Image.new('RGBA', mask.size, colors[i])
                image.paste(layer, (0, 0), mask)
            name = str(uuid.uuid4())[:4]
            image.save(f"public/images/{name}.jpg")
            result = {"path": f"/images/{name}.jpg"}

        if model_id == "facebook/maskformer-swin-base-coco" or model_id == "facebook/maskformer-swin-large-ade":
            image = load_image(request.get_json()["img_url"])
            inputs = pipes[model_id]["feature_extractor"](images=image, return_tensors="pt").to(pipes[model_id]["device"])
            outputs = pipe(**inputs)
            result = pipes[model_id]["feature_extractor"].post_process_panoptic_segmentation(outputs, target_sizes=[image.size[::-1]])[0]
            predicted_panoptic_map = result["segmentation"].cpu().numpy()
            predicted_panoptic_map = Image.fromarray(predicted_panoptic_map.astype(np.uint8))
            name = str(uuid.uuid4())[:4]
            predicted_panoptic_map.save(f"public/images/{name}.jpg")
            result = {"path": f"/images/{name}.jpg"}

    except Exception as e:
        print(e)
        traceback.print_exc()
        result = {"error": {"message": "Error when running the model inference."}}

    if "device" in pipes[model_id]:
        try:
            pipe.to("cpu")
            torch.cuda.empty_cache()
        except:
            pipe.device = torch.device("cpu")
            pipe.model.to("cpu")
            torch.cuda.empty_cache()

    if result is None:
        result = {"error": {"message": "model not found"}}
    
    end = time.time()
    during = end - start
    print(f"[ complete {model_id} ] {during}s")
    print(f"[ result {model_id} ] {result}")

    return jsonify(result)


if __name__ == '__main__':
    # temp folders
    if not os.path.exists("public/audios"):
        os.makedirs("public/audios")
    if not os.path.exists("public/images"):
        os.makedirs("public/images")
    if not os.path.exists("public/videos"):
        os.makedirs("public/videos")
        
    waitress.serve(app, host=config["local_inference_endpoint"].get("host", "127.0.0.1"), port=port)