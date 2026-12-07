"""Download the local expert models: only the files Jarvis loads, not whole repositories.

    python download.py                      # into ./ (the models folder), tier from --tier
    python download.py --tier full --dir D:/jarvis-models
    python download.py --only runwayml/stable-diffusion-v1-5 openai/whisper-base --dir E:/jarvis-hdd

A whole `git clone` of these repositories is well over 100 GB (every checkpoint format);
this script takes only the safetensors (or bin) weights in the precision Jarvis uses,
about 30 GB for the full tier. Already downloaded files are skipped, so it can be re-run.
"""
import argparse
import fnmatch
import os
import sys

from huggingface_hub import HfApi, snapshot_download

# local folder name -> Hugging Face repository (runwayml/stable-diffusion-v1-5 was taken down;
# stable-diffusion-v1-5/stable-diffusion-v1-5 is its maintained mirror)
SOURCES = {"runwayml/stable-diffusion-v1-5": "stable-diffusion-v1-5/stable-diffusion-v1-5"}

FP16_VARIANT = {"runwayml/stable-diffusion-v1-5", "damo-vilab/text-to-video-ms-1.7b", "lambdalabs/sd-image-variations-diffusers"}

MINIMAL = [
    "runwayml/stable-diffusion-v1-5",
    "lllyasviel/ControlNet",
    "lllyasviel/sd-controlnet-canny", "lllyasviel/sd-controlnet-depth", "lllyasviel/sd-controlnet-hed",
    "lllyasviel/sd-controlnet-mlsd", "lllyasviel/sd-controlnet-openpose", "lllyasviel/sd-controlnet-scribble",
    "lllyasviel/sd-controlnet-seg",
]
STANDARD = MINIMAL + [
    "openai/whisper-base", "microsoft/speecht5_asr", "Intel/dpt-large", "facebook/detr-resnet-50-panoptic",
    "facebook/detr-resnet-101", "google/owlvit-base-patch32", "impira/layoutlm-document-qa",
    "ydshieh/vit-gpt2-coco-en", "dandelin/vilt-b32-finetuned-vqa",
]
FULL = STANDARD + [
    "nlpconnect/vit-gpt2-image-captioning", "damo-vilab/text-to-video-ms-1.7b",
    "lambdalabs/sd-image-variations-diffusers", "microsoft/speecht5_vc", "microsoft/speecht5_hifigan",
    "facebook/maskformer-swin-base-coco", "Intel/dpt-hybrid-midas",
]
DATASETS = {"full": ["Matthijs/cmu-arctic-xvectors"]}
# Loaded by their Hugging Face id: downloaded into the Hugging Face cache, not the models folder.
HUB_CACHE = {"full": ["JorisCos/DCCRNet_Libri1Mix_enhsingle_16k", "espnet/kan-bayashi_ljspeech_vits"]}
TIERS = {"minimal": MINIMAL, "standard": STANDARD, "full": FULL}

# Only the four annotator checkpoints from the (very large) ControlNet repository.
SPECIAL = {
    "lllyasviel/ControlNet": [
        "annotator/ckpts/body_pose_model.pth", "annotator/ckpts/mlsd_large_512_fp32.pth",
        "annotator/ckpts/network-bsds500.pth", "annotator/ckpts/dpt_hybrid-midas-501f0c75.pt",
    ],
}

CONFIG_FILES = ["*.json", "*.txt", "*.model", "*.yaml", "*.py", "*.tiktoken", "*vocab*", "*merges*", "*.md"]
SKIP = ["*.ckpt", "*.h5", "*.msgpack", "*.onnx", "*.onnx_data", "*.ot", "*.tflite", "*.pb", "*/flax_model*",
        "*.mlmodel*", "*.gguf", "*non_ema*", "*.ema.*", "*openvino*", "*.xml", "*coreml*", "*.mlpackage*"]


def weight_files(local_name, files):
    """Pick one weight format per folder: fp16 variant for the diffusion models, safetensors over bin."""
    weights = [f for f in files if f.endswith((".safetensors", ".bin", ".pth", ".pt"))
               and not any(fnmatch.fnmatch(f, p) for p in SKIP)]
    chosen = []
    by_dir = {}
    for f in weights:
        by_dir.setdefault(os.path.dirname(f), []).append(f)
    diffusers_repo = "model_index.json" in files
    for folder, names in by_dir.items():
        if diffusers_repo and folder == "":
            continue  # single-file checkpoints next to the diffusers folders are not used
        if local_name in FP16_VARIANT and any(".fp16." in n for n in names):
            names = [n for n in names if ".fp16." in n]
        else:
            names = [n for n in names if ".fp16." not in n] or names
        if any(n.endswith(".safetensors") for n in names):
            names = [n for n in names if n.endswith(".safetensors")]
        chosen += names
    return chosen


def files_to_get(local_name, files):
    if local_name in SPECIAL:
        return [f for f in SPECIAL[local_name] if f in files]
    config = [f for f in files if any(fnmatch.fnmatch(os.path.basename(f), p) for p in CONFIG_FILES)
              and not any(fnmatch.fnmatch(f, p) for p in SKIP)]
    return sorted(set(config + weight_files(local_name, files)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tier", choices=list(TIERS), default="full", help="same as local_deployment in the config")
    parser.add_argument("--dir", default=os.path.dirname(os.path.abspath(__file__)), help="target models folder")
    parser.add_argument("--only", nargs="*", help="download just these models")
    parser.add_argument("--dry-run", action="store_true", help="list the files and the total size, download nothing")
    args = parser.parse_args()

    api = HfApi()
    names = args.only or TIERS[args.tier]
    total = 0
    for local_name in names:
        repo = SOURCES.get(local_name, local_name)
        info = api.model_info(repo, files_metadata=True)
        sizes = {s.rfilename: (s.size or 0) for s in info.siblings}
        wanted = files_to_get(local_name, list(sizes))
        size = sum(sizes[f] for f in wanted)
        total += size
        print(f"{local_name:45s} {size / 2**30:6.2f} GB  ({len(wanted)} files)")
        if not args.dry_run:
            snapshot_download(repo, local_dir=os.path.join(args.dir, local_name), allow_patterns=wanted)
    if not args.only:
        for dataset in DATASETS.get(args.tier, []):
            print(f"{dataset:45s} (dataset)")
            if not args.dry_run:
                snapshot_download(dataset, repo_type="dataset", local_dir=os.path.join(args.dir, dataset))
        for repo in HUB_CACHE.get(args.tier, []):
            print(f"{repo:45s} (Hugging Face cache)")
            if not args.dry_run:
                snapshot_download(repo)
    print(f"total: {total / 2**30:.1f} GB in {args.dir}")


if __name__ == "__main__":
    sys.exit(main())
