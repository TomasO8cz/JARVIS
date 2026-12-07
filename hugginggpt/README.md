<p align="center">
<img src="./assets/logo.png" width="30%"> <br>
</p>

<div align="center">
<h1>HuggingGPT</h1>
  <div align="center">
  <a href="https://opensource.org/licenses/Apache-2.0">
    <img alt="License: Apache 2.0" src="https://img.shields.io/badge/License-Apache%202.0-4E94CE.svg"> 
  </a>
  <a href="https://arxiv.org/abs/2303.17580">
    <img alt="License: Apache 2.0" src="https://img.shields.io/badge/arXiv-Paper-<COLOR>.svg"> 
  </a>
  <a href="https://huggingface.co/spaces/microsoft/HuggingGPT">
    <img alt="License: Apache 2.0" src="https://img.shields.io/badge/%F0%9F%A4%97-Open%20in%20Spaces-blue"> 
  </a>
</div>
<h3>Solving AI Tasks with ChatGPT and its Friends in HuggingFace<h3>
</div>

<p align="center">
<img width="100%" alt="image" src="./assets/intro.png">    
</p>


<!-- 
[![arXiv](https://img.shields.io/badge/arXiv-Paper-<COLOR>.svg)](https://arxiv.org/abs/2303.17580)
[![Open in Spaces](https://img.shields.io/badge/%F0%9F%A4%97-Open%20in%20Spaces-blue)](https://huggingface.co/spaces/microsoft/HuggingGPT) -->


## Updates
+  [2023.07.28] We are now in the process of planning evaluation and project rebuilding. We will release a new version of Jarvis in the near future.
+  [2023.07.24] We released a light langchain version of Jarvis. See <a href="https://github.com/langchain-ai/langchain/tree/master/libs/experimental/langchain_experimental/autonomous_agents/hugginggpt">here</a>.
+  [2023.04.16] Jarvis now supports the OpenAI service on the Azure platform and the GPT-4 model.
+  [2023.04.06] We added the Gradio demo and built the web API for `/tasks` and `/results` in `server` mode.
   +  The Gradio demo is now hosted on Hugging Face Space. (Build with `inference_mode=hybrid` and `local_deployment=standard`)
   +  The Web API `/tasks` and `/results` access intermediate results for `Stage #1`: task planning and `Stage #1-3`: model selection with execution results. See <a href="#Server">here</a>.
+  [2023.04.03] We added the CLI mode and provided parameters for configuring the scale of local endpoints.
   +  You can enjoy a lightweight experience with Jarvis without deploying the models locally. See <a href="#Configuration">here</a>.
   +  Just run `python awesome_chat.py --config configs/config.lite.yaml` to experience it.
+  [2023.04.01] We updated a version of code for building.

## Overview

Language serves as an interface for LLMs to connect numerous AI models for solving complicated AI tasks!

See our paper: [HuggingGPT: Solving AI Tasks with ChatGPT and its Friends in HuggingFace](http://arxiv.org/abs/2303.17580), Yongliang Shen, Kaitao Song, Xu Tan, Dongsheng Li, Weiming Lu and Yueting Zhuang (the first two authors contribute equally)

<p align="center"><img src="./assets/overview.jpg"></p>

We introduce a collaborative system that consists of **an LLM as the controller** and **numerous expert models as collaborative executors** (from HuggingFace Hub). The workflow of our system consists of four stages:
+ **Task Planning**: Using ChatGPT to analyze the requests of users to understand their intention, and disassemble them into possible solvable tasks.
+ **Model Selection**: To solve the planned tasks, ChatGPT selects expert models hosted on Hugging Face based on their descriptions.
+ **Task Execution**: Invokes and executes each selected model, and return the results to ChatGPT.
+ **Response Generation**: Finally, using ChatGPT to integrate the prediction of all models, and generate responses.

## System Requirements

### Default (Recommended)

For `configs/config.default.yaml`:

+ Ubuntu 16.04 LTS
+ VRAM >= 24GB
+ RAM > 12GB (minimal), 16GB (standard), 80GB (full)
+ Disk > 284GB 
  + 42GB for `damo-vilab/text-to-video-ms-1.7b`
  + 126GB for `ControlNet`
  + 66GB for `stable-diffusion-v1-5`
  + 50GB for others
  
### Minimum (Lite)

For `configs/config.lite.yaml`:

+ Ubuntu 16.04 LTS
+ Nothing else

The configuration `configs/config.lite.yaml` does not require any expert models to be downloaded and deployed locally. However, it means that Jarvis is restricted to models running stably on HuggingFace Inference Endpoints.

## Quick Start

First replace `openai.key` and `huggingface.token` in `server/configs/config.default.yaml` with **your personal OpenAI Key** and **your Hugging Face Token**, or put them in the environment variables `OPENAI_API_KEY` and `HUGGINGFACE_ACCESS_TOKEN` respectively. Then run the following commands:

<span id="Server"></span>

### One-click install on Windows

`irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1 | iex` in PowerShell, or [`installer/JarvisSetup.exe`](../installer/JarvisSetup.exe), installs and sets up everything: Python 3.10, Ollama with a local model for your GPU, the expert models (SSD/HDD split), Claude Code and Codex as your plans allow (no subscription needed), Tailscale for the iPhone, shortcuts, autostart, sign-ins and a final check. Updates, checks, sign-ins and an offline USB bundle for other PCs: [installer/README.md](../installer/README.md).

### For Server:

```bash
# setup env
cd server
conda create -n jarvis python=3.10 # the Claude SDK (anthropic) needs Python 3.10+
conda activate jarvis
conda install pytorch torchvision torchaudio pytorch-cuda=11.7 -c pytorch -c nvidia
pip install -r requirements.txt

# download models: only the files that are loaded (about 30 GB for the full tier, not 100+ GB)
cd models
bash download.sh --tier full # Windows: .\download.ps1 --tier full; --dir D:/jarvis-models to pick a drive; --dry-run lists sizes

# run server
cd ..
python models_server.py --config configs/config.default.yaml # required when `inference_mode` is `local` or `hybrid`
python awesome_chat.py --config configs/config.default.yaml --mode server
```

#### A personal assistant: `profile`

After each conversation the local model (no subscription usage) picks out lasting preferences and facts about the user (apps and services they use, people, how they want things done) and the topic of the request, in the background. Topics are counted by time of day and weekday/weekend as habits. Both go into Jarvis's instructions, so it fills in what the user leaves open the way they would want and, when it fits, offers what they usually want at that time. It also learns from mistakes: failed tasks, crashes and the user saying the previous answer was wrong become short lessons that Jarvis follows from then on. Every conversation is kept in `data/memory.jsonl`, and the earlier conversations most related to a new request are given to Jarvis with it, so it remembers across restarts; "zapamatuj si, že ..." stores a fact word for word. Facts are in `data/profile.json` on the PC; "zapomeň, že ..." removes a fact.

#### How the local model learns

1. Worked examples, from the first correction: before the local model answers, Jarvis shows it up to `recall_examples` (2) earlier requests most like this one, with the answer the leading model wrote or corrected. No training needed.
2. Fine-tuning, after a few hundred corrections: `python finetune/train_lora.py --check` says when there are `--min-new` (300) new examples; `python finetune/train_lora.py` then trains a LoRA adapter with Unsloth on the PC (4-bit, 8 GB GPU, about 30 to 60 minutes), exports it to GGUF and registers it in Ollama as `jarvis-local`, which Jarvis uses from its next start.

#### Local first: `routing.style`

With `style: local_first` (the default) the local model does the main work on every stage, hard ones included. Before a hard stage (`advise_stages`: planning and the final answer) the leading model (Claude, or ChatGPT) gives the local model short guidance: key facts, the approach, the output format and the mistakes to avoid. After it, the leading model reviews the local answer and edits it if needed. In `both`, ChatGPT only suggests ideas: Claude gets them with the request and turns what is correct into the guidance, and Claude does all reviews and edits. ChatGPT reviews only during a Claude outage, and such answers are still marked as not checked by Claude; the local model learns only from Claude's checks. `routing.decider: chatgpt` is the mirror image: ChatGPT decides, guides, reviews and edits, and Claude only suggests ideas (and takes over during a ChatGPT outage). If the local model fails, the leading model does the stage. `style: lead_first` brings back the leading model doing the stages listed in `stages`.

#### No subscription needed: `subscriptions`

Jarvis runs without any subscription. Set what you have in `subscriptions` (`claude`: none, free, pro, max5, max20, api; `chatgpt`: none, free, go, plus, pro, api), and the settings marked `auto` follow from it (`tiers.py`): who leads, the Claude backend, the weekly Claude budget (Pro 25, Max5 125, Max20 500, API 10 USD a week) and how much work the leading model takes. With none, Jarvis runs fully on the local model: `local.model: auto` picks it for the GPU and RAM (qwen3:8b on 8 GB VRAM), `local.vision_model: auto` adds a local vision model for images, task plans are checked for valid JSON and fixed by the local model, and text-to-speech uses the free Edge TTS. Claude Free has no Claude Code, so it counts as none. ChatGPT Free and Go do not list the Codex CLI; Jarvis tries them and sets ChatGPT aside if the plan refuses.

#### Which AI leads: `primary_provider`

`primary_provider` in the config picks the subscription that plans, writes the answers and checks the local model: `claude` (Claude Pro + local), `chatgpt` (ChatGPT through the Codex CLI + local, Claude not used), `both` (Claude leads, ChatGPT takes over and reviews when Claude is unavailable or out of its weekly budget) or `local` (offline, local model only).

#### Expert models on demand

With `lazy_loading` (in `configs/config.pc.yaml`), every expert model can be installed but none is loaded at start: a model is loaded when a task needs it, kept in RAM up to `max_ram_gb`, and unloaded when it is the least recently used one and room is needed, or after `idle_unload_minutes`. So `local_deployment: full` runs on 16 GB RAM and 8 GB VRAM. `models_dirs` can split the models over an SSD and an HDD (searched in order). `GET /loaded` on the model server shows what is in RAM. If a model is not downloaded or fails to load, the task runs online.

#### Controller LLM: Claude + a local model

The controller LLM (task planning, model selection and the final answer) runs on Claude and on a local model served by [Ollama](https://ollama.com), chosen per request:

+ **Claude** (`claude-opus-5-5`) plans the tasks and writes the final answer. Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY` (or `anthropic.api_key` in the config).
+ **The local model** (`ollama pull llama3.1:8b`, then keep `ollama serve` running) does the repetitive and token-heavy work: model selection for every task, plain conversation, and any request larger than `routing.max_claude_input_tokens`. This keeps Claude usage low.
+ If one backend is unreachable (offline, no credentials, Ollama stopped), the other one takes over and the failed one is skipped for `routing.cooldown_seconds`.

Tune it in the `anthropic`, `local` and `routing` sections of `configs/config.default.yaml`: `routing.mode: claude` or `routing.mode: local` forces one backend, and `routing.stages` sets the preferred backend per stage. Remove the `routing` section to use Claude only.

**Claude checks the local model, and the local model learns from Claude** (`routing.learning`):

+ While the local model is not yet reliable for a stage, Claude checks every local answer for it, and replaces the answer when it is wrong.
+ The approval rate per stage is kept in `data/distill/local_stats.json`. Once a stage has at least `min_reviews` checks with at least `target_accuracy` approved, Claude only spot-checks `spot_check_rate` of its answers.
+ Every answer Claude writes or corrects, and every local answer Claude approves, is saved to `data/distill/<stage>.jsonl` in the chat format that fine-tuning tools for local models (Unsloth, Axolotl, LLaMA-Factory) read, so the local model can be fine-tuned on Claude's work.
+ In `config.pc.yaml` Claude checks every local answer (`review_rate` and `spot_check_rate` at 1.0). An answer Claude could not check (weekly budget used up, offline) says so.

For a PC with 16 GB RAM and an 8 GB GPU (e.g. RTX 4060), use `configs/config.pc.yaml`: `local_deployment: standard`, fewer candidate models, and the local LLM is unloaded from the GPU before an expert model runs. The comments at its top list the Ollama settings to use.

**Online fallbacks** (`online` in `configs/config.pc.yaml`): a task with no local model, or whose local model fails, runs online. Claude handles images, OCR, documents and text tasks; Edge TTS (free, no key) handles speech; Hugging Face Inference Providers can handle the rest (ASR, segmentation, ...), but they are paid, so they run only with `online.allow_paid: true`. Text-to-video is paid per video and also needs an entry in `online.tasks`. The assistant's name is `assistant_name: Jarvis` in the config (and `VITE_ASSISTANT_NAME` for the web client); change both to rename it. By default it decides on its own for reversible steps and asks only before irreversible ones. Start a message with `lokálně:` (or `local:`) to run that one request only on the local model. A Claude refusal is final and is not passed on to another backend. The language is set by `language: cs` (default) or `en`, for answers, speech and the web client (`VITE_LANGUAGE`). On `local_deployment: standard`, text-to-image also runs locally by reusing the Stable Diffusion weights the ControlNet pipeline already loads.

**Subscriptions instead of API keys** (`config.pc.yaml`, personal use on your own PC):

+ `anthropic.backend: claude_code` runs Claude through Claude Code (`claude -p`) signed in with a Claude Pro/Max plan. Anthropic allows this for your own use; a product for other people must use an API key.
+ `chatgpt` runs ChatGPT through the OpenAI Codex CLI (`codex exec`) signed in with a ChatGPT plan (`codex login`). Whether a plan (e.g. ChatGPT Go) includes Codex CLI is up to OpenAI; if it does not, JARVIS skips ChatGPT.
+ `routing.fallback_order: [claude, chatgpt, local]`: when Claude is out of budget or at its limit, ChatGPT takes the work before the local model. Claude checks every ChatGPT and local answer it can afford.
+ `routing.budget` paces Claude over the week: a primary share for planning and answers, a review share for checks, an even daily pace with a one-day head start, and recalibration when Claude reports the weekly limit. Usage is stored in `data/claude_budget.json`.

For a fully offline setup with no cloud calls at all, use `configs/config.local.yaml` (local model only, `inference_mode: local`, no HuggingFace token needed).

The web client reads `VITE_HUGGINGGPT_BASE_URL`, `VITE_CHAT_GPT_URL` and `VITE_CHAT_GPT_LLM` from `web/.env.local`; its direct chat mode defaults to the local Ollama server.

#### Connected apps

JARVIS can use your apps (`apps` in `configs/config.pc.yaml`, code in `server/apps/`): music (Spotify, or any player through the Windows media controls), Google Calendar and Outlook calendar, spreadsheets attached to e-mails turned into calendar events, reading Gmail and Outlook mail, Microsoft 365 (OneDrive, To Do, Excel, Word, PowerPoint), Google Workspace (Drive, Docs, Sheets, Slides) and opening apps on Windows. The planner gets one task per app (`music-control`, `calendar`, `email-to-calendar`, `email`, `onedrive`, `todo`, `excel`, `word`, `powerpoint`, `google-drive`, `google-sheets`, `google-docs`, `google-slides`, `open-app`); the LLM (stage `app_command`, Claude by default) only turns the request into a strict JSON command, and the code carries it out through the app's API, checks dates, never guesses which event to change, and never creates the same event twice.

Sign in once on the PC: `python apps_setup.py login google`, `login microsoft`, `login spotify`, then `python apps_setup.py check`. Step-by-step setup: [APPS_GUIDE.md](APPS_GUIDE.md) (English), [APPS_NAVOD.md](APPS_NAVOD.md) (Czech). The apps answer in the top-level `language` (`cs` by default, or `en`) and understand commands in both languages. Tests: `python -m pytest tests` in `server`.

#### Modes: game, school, work, night

JARVIS has notification modes (`modes` in `configs/config.pc.yaml`, code in `server/modes/`). Each mode says where JARVIS' notifications go: a Windows notification on the PC, a push to the iPhone (free ntfy app), both, a summary when the mode ends, or nowhere. Game mode turns on by itself when a program you marked as a game starts ("tohle je hra" while it runs, or `python modes_setup.py add hra.exe`): notifications go to the phone, the local model leaves the GPU, expert models run online, background work waits, the High performance power plan and a higher game priority are set, and listed apps close; everything is put back when the game ends (also after a crash). School mode follows a two-week timetable or a command ("jsem ve škole do 14:30"), work mode follows shift events in the calendar, night mode a schedule. Setup: [MODES_NAVOD.md](MODES_NAVOD.md) (Czech), [MODES_GUIDE.md](MODES_GUIDE.md) (English).

**iCloud and iPhone** (tasks `icloud-photos`, `icloud-drive`, `contacts`, `iphone-notifications`, `iphone-send`, `phone-call`, and `icloud` as a calendar): iCloud Calendar and Contacts over CalDAV/CardDAV with an app-specific password (`python apps_setup.py login icloud`), photos and iCloud Drive through the iCloud for Windows folders, texts, calls and notifications through Microsoft Phone Link, and Apple Shortcuts through `server/iphone_bridge.py`. Texts are sent only after you confirm. What works and what Apple does not allow: [ICLOUD_IPHONE_NAVOD.md](ICLOUD_IPHONE_NAVOD.md) (Czech), [ICLOUD_IPHONE_GUIDE.md](ICLOUD_IPHONE_GUIDE.md) (English).

**PC control** (`pc_control` in `config.pc.yaml`): files and folders, programs, sound, brightness, Wi-Fi, power, display and Windows settings, clipboard, screenshots, commands, and any app through the screen with mouse and keyboard. Reversible steps run on their own and can be undone ("vrať to"); irreversible ones wait for "ano <code>" from the PC or the iPhone; Windows, program and JARVIS folders are never changed; every step is logged. Check it on the PC with `python pc_selftest.py`. Guide: [PC_NAVOD.md](PC_NAVOD.md) (Czech), [PC_GUIDE.md](PC_GUIDE.md) (English).

**Jarvis Hub** (`hub/`): one app for every setting above, with status, sign-ins, the PC action log with undo, iPhone access, updates and backups of the settings. Open the "Jarvis Hub" shortcut or run `pythonw hub/hub.py`. See [hub/README.md](hub/README.md).

JARVIS can also write to and call the iPhone (`comms` in `configs/config.pc.yaml`, code in `server/comms/`): a Telegram bot of your own for two-way chat with text and voice messages (speech recognized on the PC with faster-whisper, answers spoken with Edge TTS), "📞 Jarvis volá" pushes that open a hands-free voice call page in Safari (through Tailscale, only your devices), a morning briefing, calendar reminders, important e-mails, PC alerts, and reminders or calls you ask for ("zavolej mi v 6:45"). The modes decide where messages go and whether Jarvis may call. Real phone calls through Twilio are paid and off by default. Setup: [KOMUNIKACE_NAVOD.md](KOMUNIKACE_NAVOD.md) (Czech), `python comms_setup.py telegram|call|test`.

Now you can access Jarvis' services by the Web API. 

+ `/hugginggpt` --method `POST`, access the full service.
+ `/tasks` --method `POST`, access intermediate results for Stage #1.
+ `/results` --method `POST`, access intermediate results for Stage #1-3.

For example:

```bash
# request
curl --location 'http://localhost:8004/tasks' \
--header 'Content-Type: application/json' \
--data '{
    "messages": [
        {
            "role": "user",
            "content": "based on pose of /examples/d.jpg and content of /examples/e.jpg, please show me a new image"
        }
    ]
}'

# response
[{"args":{"image":"/examples/d.jpg"},"dep":[-1],"id":0,"task":"openpose-control"},{"args":{"image":"/examples/e.jpg"},"dep":[-1],"id":1,"task":"image-to-text"},{"args":{"image":"<GENERATED>-0","text":"<GENERATED>-1"},"dep":[1,0],"id":2,"task":"openpose-text-to-image"}]
```


### For Web:

We provide a user-friendly web page. After starting `awesome_chat.py` in a server mode, you can run the commands to communicate with Jarvis in your browser:
 
- you need to install `nodejs` and `npm` first.
- [ IMPORTANT ] if you are running the web client on another machine, you need set `http://{LAN_IP_of_the_server}:{port}/` to `HUGGINGGPT_BASE_URL` of `web/src/config/index.ts`.
- if you want to use the video generation feature, you need to compile `ffmpeg` manually with H.264.
- you can switch to ChatGPT by `double click` on the setting icon!

```bash
cd web
npm install
npm run dev
```

```bash
# Optional: Install ffmpeg
# This command need be executed without errors.
LD_LIBRARY_PATH=/usr/local/lib /usr/local/bin/ffmpeg -i input.mp4 -vcodec libx264 output.mp4
```

<span id="Gradio"></span>

### For Gradio

The Gradio demo is now hosted on Hugging Face Space. You can also run the following commands to start the demo locally:

```bash
python models_server.py --config configs/config.gradio.yaml
python run_gradio_demo.py --config configs/config.gradio.yaml

# or run the HF Space as a Docker image (Build with `inference_mode=hibrid` and `local_deployment=standard`)
docker run -it -p 7860:7860 --platform=linux/amd64 registry.hf.space/microsoft-hugginggpt:latest python app.py
```

### For CLI:

You can also run Jarvis more easily in CLI mode:

```bash
cd server
python awesome_chat.py --config configs/config.default.yaml --mode cli
```

Examples of CLI mode:

```
Welcome to Jarvis! A collaborative system that consists of an LLM as the controller and numerous expert models as collaborative executors. Jarvis can plan tasks, schedule Hugging Face models, generate friendly responses based on your requests, and help you with many things. Please enter your request (`exit` to exit).
[ User ]: Given a collection of image A: /examples/a.jpg, B: /examples/b.jpg, C: /examples/c.jpg, please tell me how many zebras in these picture?
[ Jarvis ]: Based on your request, I have used several models to process the images you provided. For the image A: /examples/a.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "a cat sitting on a window sill looking out". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/a3dc.jpg', which contains two objects with labels 'potted plant' and 'cat'. For the image B: /examples/b.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "two zebras standing in a field of dry grass". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/f5df.jpg', which contains three objects with labels 'zebra'. For the image C: /examples/c.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "a zebra standing in a field of tall grass". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/69c7.jpg', which contains one object with label 'zebra'. Finally, I used the canny-control model canny-control to generate the image '/images/7e18.png' based on the image /examples/f.jpg. Therefore, there are four zebras in these pictures. Is there anything else I can help you with?
[ User ]: Please answer all the named entities in the sentence: Iron Man is a superhero appearing in American comic books published by Marvel Comics. The character was co-created by writer and editor Stan Lee, developed by scripter Larry Lieber, and designed by artists Don Heck and Jack Kirby.
[ Jarvis ]: Sure, I understand your request. Based on the inference results of the models, I will answer your request step by step. Firstly, I used the token-classification model dslim/bert-base-NER to recognize the named entities in the sentence. The inference result is that the named entities are Iron Man, Stan Lee, Larry Lieber, Don Heck and Jack Kirby. Then, I used the question-answering model deepset/roberta-base-squad2 to answer your request. The inference result is that there is no output since the context cannot be empty. Therefore, I cannot make it. I hope this answer your request. Is there anything else I can help you with?
[ User ]: Please generate a canny image based on /examples/f.jpg
[ Jarvis ]: Sure. I have generated a canny image based on /examples/f.jpg. To do this, I first used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text description of the image, which is "a herd of giraffes and zebras grazing in a field". Then I used the canny-control model to generate the canny image of the original image, which is stored in the path "/images/1ea2.png". Finally, I used the canny-text-to-image model lllyasviel/sd-controlnet-canny to generate the canny image based on the text description and the canny image, which is stored in the path "/images/ba66.png". Do you need anything else?
```


## Configuration

The server-side configuration file is `server/configs/config.default.yaml`, and some parameters are presented as follows:

+ `model`: LLM, currently supports `text-davinci-003`. We are working on integrating more open-source LLMs.
+ `inference_mode`: mode of inference endpoints
  + `local`: only use the local inference endpoints
  + `huggingface`: only use the Hugging Face Inference Endpoints **(free of local inference endpoints)**
  + `hybrid`: both of `local` and `huggingface`
+ `local_deployment`: scale of locally deployed models, works under `local` or `hybrid` inference mode:
  +  `minimal` (RAM>12GB, ControlNet only)
  +  `standard` (RAM>16GB, ControlNet + Standard Pipelines)
  +  `full` (RAM>42GB, All registered models)

On a personal laptop, we recommend the configuration of `inference_mode: hybrid `and `local_deployment: minimal`. But the available models under this setting may be limited due to the instability of remote Hugging Face Inference Endpoints.

## NVIDIA Jetson Embedded Device Support
A [Dockerfile](./Dockerfile.jetson) is included that provides experimental support for [NVIDIA Jetson embedded devices](https://developer.nvidia.com/embedded-computing).  This image provides accelerated ffmpeg, pytorch, torchaudio, and torchvision dependencies.  To build the docker image, [ensure that the default docker runtime is set to 'nvidia'](https://github.com/NVIDIA/nvidia-docker/wiki/Advanced-topics#default-runtime).  A pre-built image is provided at https://hub.docker.com/r/toolboc/nv-jarvis.

```bash
#Build the docker image
docker build --pull --rm -f "Dockerfile.jetson" -t toolboc/nv-jarvis:r35.2.1 
```

Due to to memory requirements, JARVIS is required to run on Jetson AGX Orin family devices (64G on-board RAM device preferred) with config options set to:
* `inference_mode: local` 
* `local_deployment: standard`  

Models and configs are recommended to be provided through a volume mount from the host to the container as shown in the `docker run` step below.  It is possible to uncomment the `# Download local models` section of the [Dockerfile](./Dockerfile.jetson) to build a container with models included.

### Start the model server, awesomechat, and web app on Jetson Orin AGX

```bash
# run the container which will automatically start the model server
docker run --name jarvis --net=host --gpus all -v ~/jarvis/configs:/app/server/configs -v ~/src/JARVIS/server/models:/app/server/models toolboc/nv-jarvis:r35.2.1

# (wait for model server to complete initialization)

# start awesome_chat.py 
docker exec jarvis python3 awesome_chat.py --config configs/config.default.yaml --mode server

#start the web application (application will be acessible at http://localhost:9999)
docker exec jarvis npm run dev --prefix=/app/web
```

## Screenshots

<p align="center"><img src="./assets/screenshot_q.jpg"><img src="./assets/screenshot_a.jpg"></p>

## Citation
If you find this work useful in your method, you can cite the paper as below:

    @inproceedings{shen2023hugginggpt,
      author = {Shen, Yongliang and Song, Kaitao and Tan, Xu and Li, Dongsheng and Lu, Weiming and Zhuang, Yueting},
      booktitle = {Advances in Neural Information Processing Systems},
      title = {HuggingGPT: Solving AI Tasks with ChatGPT and its Friends in HuggingFace},
      year = {2023}
    }

## Acknowledgement

- [ChatGPT](https://platform.openai.com/)
- [Hugging Face](https://huggingface.co/)
- [ControlNet](https://github.com/lllyasviel/ControlNet)
- [ChatGPT-vue](https://github.com/lianginx/chatgpt-vue)
