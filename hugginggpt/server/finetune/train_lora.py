"""Teach the local model what the leading model (Claude) corrected: LoRA fine-tuning on this PC.

Jarvis saves every answer the leading model wrote or corrected, and every local answer it
approved, in data/distill/*.jsonl. Once enough new examples are there, this script trains a
LoRA adapter on the local model with Unsloth (4-bit, fits an 8 GB GPU), exports it to GGUF,
and registers it in Ollama as `jarvis-local`. Jarvis then uses it instead of the base model
(data/distill/finetuned.json), as long as the base model has not changed.

    python finetune/train_lora.py --check     # exit 0 when there are enough new examples
    python finetune/train_lora.py --dry-run   # build the training set only, no GPU needed
    python finetune/train_lora.py             # train, export, `ollama create jarvis-local`

Run it from hugginggpt/server when the PC is idle (about 30 to 60 minutes on an RTX 4060).
Needs: pip install unsloth (plus triton-windows on Windows), and Ollama.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

DISTILL = "data/distill"
STATE = os.path.join(DISTILL, "finetuned.json")
SOURCES = {"claude", "chatgpt", "claude_correction", "chatgpt_correction", "local_approved"}
# Ollama model -> the same model on Hugging Face, pre-quantized to 4 bit by Unsloth.
BASE_MODELS = {
    "qwen3:1.7b": "unsloth/Qwen3-1.7B-unsloth-bnb-4bit",
    "qwen3:4b": "unsloth/Qwen3-4B-unsloth-bnb-4bit",
    "qwen3:8b": "unsloth/Qwen3-8B-unsloth-bnb-4bit",
    "qwen3:14b": "unsloth/Qwen3-14B-unsloth-bnb-4bit",
    "llama3.1:8b": "unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit",
}


def load_state():
    if os.path.exists(STATE):
        with open(STATE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def load_examples():
    examples = []
    for path in sorted(glob.glob(os.path.join(DISTILL, "*.jsonl"))):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    example = json.loads(line)
                except ValueError:
                    continue
                if example.get("source") in SOURCES and isinstance(example.get("messages"), list):
                    messages = [m for m in example["messages"] if isinstance(m.get("content"), str)]
                    if len(messages) >= 2 and messages[-1]["role"] == "assistant":
                        examples.append({"messages": messages, "time": example.get("time", "")})
    return examples


def resolve_base(config_path):
    import yaml
    sys.path.insert(0, os.getcwd())
    import tiers
    config = tiers.apply(yaml.safe_load(open(config_path, "r", encoding="utf-8")), log=lambda m: None)
    return config["local"]["model"]


def wait_while_gaming():
    """Training takes the whole GPU, so it does not start while Jarvis' game mode is on
    (modes/signal.py). A training already running is paused by game mode and resumed after."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        from modes.signal import game_active
    except ImportError:
        return
    if game_active():
        print("game mode is on: training waits until the game ends")
        while game_active():
            time.sleep(60)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="configs/config.pc.yaml")
    parser.add_argument("--min-new", type=int, default=300, help="new examples needed since the last training")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--epochs", type=float, default=2)
    parser.add_argument("--max-seq-length", type=int, default=3072)
    parser.add_argument("--name", default="jarvis-local")
    args = parser.parse_args()

    state = load_state()
    examples = load_examples()
    new = [e for e in examples if e["time"] > state.get("trained_until", "")]
    print(f"{len(examples)} examples, {len(new)} new since the last training (needs {args.min_new})")
    if args.check:
        return 0 if len(new) >= args.min_new else 1
    if not examples:
        print("nothing to train on yet")
        return 1

    base = resolve_base(args.config)
    hf_base = BASE_MODELS.get(base)
    if not hf_base:
        print(f"no Hugging Face match for the local model {base}; add it to BASE_MODELS")
        return 1
    print(f"base model: {base} ({hf_base})")
    if args.dry_run:
        with open(os.path.join(DISTILL, "train_preview.jsonl"), "w", encoding="utf-8") as f:
            for e in examples:
                f.write(json.dumps({"messages": e["messages"]}, ensure_ascii=False) + "\n")
        print(f"training set written to {DISTILL}/train_preview.jsonl")
        return 0

    wait_while_gaming()
    from unsloth import FastLanguageModel  # imported here: only needed for training
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer

    model, tokenizer = FastLanguageModel.from_pretrained(hf_base, max_seq_length=args.max_seq_length, load_in_4bit=True)
    model = FastLanguageModel.get_peft_model(
        model, r=16, lora_alpha=16, lora_dropout=0, bias="none", use_gradient_checkpointing="unsloth",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    texts = [tokenizer.apply_chat_template(e["messages"], tokenize=False) for e in examples]
    texts = [t for t in texts if len(tokenizer(t)["input_ids"]) <= args.max_seq_length]
    print(f"training on {len(texts)} examples (longer ones skipped)")
    trainer = SFTTrainer(
        model=model, tokenizer=tokenizer, train_dataset=Dataset.from_list([{"text": t} for t in texts]),
        args=SFTConfig(dataset_text_field="text", max_seq_length=args.max_seq_length, per_device_train_batch_size=1,
                       gradient_accumulation_steps=8, num_train_epochs=args.epochs, learning_rate=2e-4,
                       warmup_steps=5, logging_steps=10, optim="adamw_8bit", output_dir="data/finetune/checkpoints",
                       report_to="none"))
    trainer.train()

    out_dir = "data/finetune/gguf"
    shutil.rmtree(out_dir, ignore_errors=True)
    model.save_pretrained_gguf(out_dir, tokenizer, quantization_method="q4_k_m")
    gguf = max(glob.glob(os.path.join(out_dir, "**", "*.gguf"), recursive=True), key=os.path.getsize)

    # Same chat template and parameters as the base model in Ollama, with the new weights.
    base_modelfile = subprocess.run(["ollama", "show", base, "--modelfile"], capture_output=True, text=True, check=True).stdout
    modelfile = re.sub(r"^FROM .*$", f"FROM {os.path.abspath(gguf)}", base_modelfile, count=1, flags=re.MULTILINE)
    with open(os.path.join(out_dir, "Modelfile"), "w", encoding="utf-8") as f:
        f.write(modelfile)
    subprocess.run(["ollama", "create", args.name, "-f", os.path.join(out_dir, "Modelfile")], check=True)

    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"model": f"{args.name}:latest", "base": base, "examples": len(texts),
                   "trained_until": max(e["time"] for e in examples), "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, f, indent=2)
    print(f"done: Ollama model {args.name} is used from the next start of Jarvis")
    return 0


if __name__ == "__main__":
    sys.exit(main())
