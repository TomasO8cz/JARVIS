"""Online fallbacks for expert models that do not run on this PC.

When a task has no local model (for example because `local_deployment: standard` leaves
out the large models), or the local model fails, the task runs online instead:

- `claude`: Claude reads images and documents (captions, OCR, questions about an image
  or a document, image classification) and does text tasks. Uses the Claude credentials
  already set up for the controller. Called from awesome_chat.py, which owns the client.
- `edge_tts`: text-to-speech with Microsoft Edge's online voices. Free, no key.
- `huggingface`: Hugging Face Inference Providers with the HuggingFace token from the
  config. This is paid (Inference Providers credit on the Hugging Face account), so it
  only runs with `online.allow_paid: true`.

Each result uses the same keys as local inference ("generated image", "generated audio",
"generated video", "generated text"), so the rest of JARVIS does not see a difference.
"""
import asyncio
import io
import os
import re
import uuid

import requests

# Tasks each service can do. awesome_chat.py tries the services listed for a task in
# `online.tasks` (config), in order; these are the defaults.
DEFAULT_TASK_SERVICES = {
    "image-to-text": ["claude", "local"],
    "visual-question-answering": ["claude", "local"],
    "document-question-answering": ["claude", "local"],
    "image-classification": ["claude", "local", "huggingface"],
    "question-answering": ["claude", "local"],
    "text-classification": ["claude", "local"],
    "token-classification": ["claude", "local"],
    "sentence-similarity": ["claude", "local"],
    "text-to-speech": ["edge_tts", "huggingface"],
    "text-to-image": ["huggingface"],
    "image-to-image": ["huggingface"],
    "automatic-speech-recognition": ["huggingface"],
    "image-segmentation": ["huggingface"],
    "object-detection": ["huggingface"],
    "audio-classification": ["huggingface"],
    # Paid on every provider: off unless added to `online.tasks` in the config.
    # "text-to-video": ["huggingface"],
}

# Models for Hugging Face Inference Providers. None = Hugging Face's recommended model
# for the task on its own hf-inference provider.
DEFAULT_HF_MODELS = {
    "text-to-image": "black-forest-labs/FLUX.1-schnell",
    "text-to-video": "Wan-AI/Wan2.2-TI2V-5B",
}

CZECH_LETTERS = re.compile(r"[ěščřžýáíéůúťďňĚŠČŘŽÝÁÍÉŮÚŤĎŇ]")


def new_name():
    return str(uuid.uuid4())[:8]


def read_resource(path_or_url):
    """Bytes of an image or audio given as a URL or a path under public/."""
    if path_or_url.startswith("http"):
        response = requests.get(path_or_url, timeout=30)
        response.raise_for_status()
        return response.content
    with open(path_or_url, "rb") as f:
        return f.read()


def edge_tts_speech(text, settings, language="cs"):
    import edge_tts
    voice = settings.get("voice")
    if not voice:
        # Czech voice for Czech text; with language cs also for text without Czech letters
        # unless it is clearly English. Otherwise the multilingual voice.
        looks_english = re.search(r"\b(the|and|is|are|you|of|with)\b", text, re.IGNORECASE)
        is_czech = CZECH_LETTERS.search(text) or (language == "cs" and not looks_english)
        voice = settings.get("voice_cs", "cs-CZ-VlastaNeural") if is_czech else settings.get("voice_default", "en-US-EmmaMultilingualNeural")
    name = new_name()
    path = f"public/audios/{name}.mp3"
    asyncio.run(edge_tts.Communicate(text, voice).save(path))
    return {"generated audio": f"/audios/{name}.mp3"}


def huggingface_inference(task, data, settings, token, logger):
    from huggingface_hub import InferenceClient
    models = {**DEFAULT_HF_MODELS, **(settings.get("huggingface_models") or {})}
    model = models.get(task)
    client = InferenceClient(provider=settings.get("huggingface_provider", "auto"), api_key=token or None)

    if task == "text-to-image":
        image = client.text_to_image(data["text"], model=model)
        name = new_name()
        image.save(f"public/images/{name}.png")
        return {"generated image": f"/images/{name}.png"}
    if task == "image-to-image":
        image = client.image_to_image(read_resource(data["image"]), prompt=data.get("text"), model=model)
        name = new_name()
        image.save(f"public/images/{name}.png")
        return {"generated image": f"/images/{name}.png"}
    if task == "text-to-video":
        video = client.text_to_video(data["text"], model=model)
        name = new_name()
        with open(f"public/videos/{name}.mp4", "wb") as f:
            f.write(video)
        return {"generated video": f"/videos/{name}.mp4"}
    if task == "text-to-speech":
        audio = client.text_to_speech(data["text"], model=model)
        name = new_name()
        with open(f"public/audios/{name}.flac", "wb") as f:
            f.write(audio)
        return {"generated audio": f"/audios/{name}.flac"}
    if task == "automatic-speech-recognition":
        output = client.automatic_speech_recognition(read_resource(data["audio"]), model=model)
        return {"text": output.text}
    if task == "audio-classification":
        output = client.audio_classification(read_resource(data["audio"]), model=model)
        return {"predicted": [{"label": o.label, "score": o.score} for o in output]}
    if task == "image-classification":
        output = client.image_classification(read_resource(data["image"]), model=model)
        return {"predicted": [{"label": o.label, "score": o.score} for o in output]}
    if task == "object-detection":
        from PIL import Image, ImageDraw
        img_data = read_resource(data["image"])
        output = client.object_detection(img_data, model=model)
        image = Image.open(io.BytesIO(img_data)).convert("RGB")
        draw = ImageDraw.Draw(image)
        predicted = []
        for o in output:
            box = o.box
            draw.rectangle(((box.xmin, box.ymin), (box.xmax, box.ymax)), outline=(255, 0, 0), width=2)
            draw.text((box.xmin + 5, box.ymin - 15), o.label, fill=(255, 0, 0))
            predicted.append({"label": o.label, "score": o.score, "box": {"xmin": box.xmin, "ymin": box.ymin, "xmax": box.xmax, "ymax": box.ymax}})
        name = new_name()
        image.save(f"public/images/{name}.jpg")
        return {"generated image": f"/images/{name}.jpg", "predicted": predicted}
    if task == "image-segmentation":
        import base64
        import random
        from PIL import Image
        img_data = read_resource(data["image"])
        output = client.image_segmentation(img_data, model=model)
        image = Image.open(io.BytesIO(img_data)).convert("RGB")
        predicted = []
        for o in output:
            mask = Image.open(io.BytesIO(base64.b64decode(o.mask))).convert("L").resize(image.size)
            color = (random.randint(100, 255), random.randint(100, 255), random.randint(100, 255))
            image.paste(Image.new("RGB", image.size, color), (0, 0), mask.point(lambda p: 155 if p > 0 else 0))
            predicted.append({"label": o.label, "score": o.score})
        name = new_name()
        image.save(f"public/images/{name}.jpg")
        return {"generated image": f"/images/{name}.jpg", "predicted": predicted}
    raise ValueError(f"no online Hugging Face handler for {task}")


def task_services(task, settings):
    tasks = {**DEFAULT_TASK_SERVICES, **(settings.get("tasks") or {})}
    return tasks.get(task) or []
