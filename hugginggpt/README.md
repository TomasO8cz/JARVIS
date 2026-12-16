# ORION

**Operational Reasoning and Intelligent Orchestration Network** (česky: operační systém pro inteligentní uvažování a koordinaci úkolů). *ORION – the intelligence behind everything.*

ORION is a personal assistant for your PC built on Microsoft's JARVIS/HuggingGPT. It talks with you and is the main brain that plans every request and hands the work to a local LLM, Claude, ChatGPT and the expert models, local first and online when needed. It works without any subscription and makes the most of the ones you have. See [Quick Start](#quick-start) and [How ORION works](#how-orion-works). The original HuggingGPT documentation follows below.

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

The configuration `configs/config.lite.yaml` does not require any expert models to be downloaded and deployed locally. However, it means that ORION is restricted to models running stably on HuggingFace Inference Endpoints.

## Quick Start

The recommended setup is `server/configs/config.pc.yaml` (tuned for Windows 11, 16 GB RAM and an 8 GB GPU such as the RTX 4060). No API key or subscription is required: fill in `subscriptions` with what you have, or leave both on `none` for a fully local ORION.

<span id="Server"></span>

### One-click install on Windows

`irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1 | iex` in PowerShell, or [`installer/ORIONSetup.exe`](../installer/ORIONSetup.exe), installs and sets up everything: Python 3.10, Ollama with a local model for your GPU, the expert models (SSD/HDD split), Claude Code and Codex as your plans allow (no subscription needed), Tailscale for the iPhone, shortcuts, autostart as administrator (a Task Scheduler task with the highest privileges, for full PC control; opt-out), sign-ins and a final check. Updates, checks, sign-ins and an offline USB bundle for other PCs: [installer/README.md](../installer/README.md).

### For Server:

```bash
# setup env
cd server
conda create -n orion python=3.10 # the Claude SDK (anthropic) needs Python 3.10+
conda activate orion
conda install pytorch torchvision torchaudio pytorch-cuda=11.7 -c pytorch -c nvidia
pip install -r requirements.txt

# local LLM (Ollama): ORION picks it for your GPU at start and logs the `ollama pull` to run
ollama pull qwen3:8b       # 8 GB VRAM; plus gemma3:4b for local vision

# optional subscriptions (personal use): sign in once
claude                     # Claude Pro/Max through Claude Code
codex login                # ChatGPT through the Codex CLI

# download the expert models: only the files that are loaded (about 30 GB for the full tier)
cd models
bash download.sh --tier full # Windows: .\download.ps1 --tier full; --dir D:/orion-models picks a drive; --dry-run lists sizes

# run
cd ..
python models_server.py --config configs/config.pc.yaml
python awesome_chat.py --config configs/config.pc.yaml --mode server
```

### How ORION works

ORION talks with you and is the main brain: it plans each request, splits it into tasks, hands them to the right models and modules, and brings the results together into one answer, in Czech by default (`language: cs`, or `en`). Its name is `assistant_name: ORION` in the config and `VITE_ASSISTANT_NAME` in the web client; change both to rename it.

#### Who does what: subscriptions, leading model and the local model

+ **`subscriptions`** (`claude`: none, free, pro, max5, max20, api; `chatgpt`: none, free, go, plus, pro, api). The settings marked `auto` follow from it (`tiers.py`): `primary_provider`, the Claude backend, the weekly Claude budget (Pro 25, Max5 125, Max20 500, API 10 USD a week) and the stage presets. Claude Free has no Claude Code, so it counts as none. ChatGPT Free and Go do not list the Codex CLI; ORION tries them and sets ChatGPT aside for a day if the plan refuses.
+ **`primary_provider`**: `claude`, `chatgpt`, `both` or `local` (fully offline).
+ **`routing.decider`** (with `both`): `claude` (default) decides, briefs the local model, reviews and edits; ChatGPT only contributes ideas and covers a Claude outage. `chatgpt` is the mirror image.
+ **`routing.style: local_first`** (default): the local model does the main work on every stage, hard ones included. Before a hard stage (`advise_stages`: planning and the final answer), the other model suggests ideas, and the decider checks them and writes the local model a briefing: the facts it lacks, what ORION knows about the user and from earlier conversations, the approach, the output format and the mistakes to avoid, as long as needed and no longer. Afterwards the decider reviews the local answer and edits it if needed. Stages that act on the PC or in apps (`lead_stages`) stay with the decider. If the local model fails, the decider does the stage. `style: lead_first` makes the decider do the stages in `routing.stages` itself.
+ **`local.model: auto`** picks the local LLM for the GPU and RAM (qwen3:8b on 8 GB, qwen3:14b on 12 GB, qwen3:32b on 20 GB+, qwen3:4b without a GPU); `local.vision_model: auto` adds a local vision model. Start a message with `lokálně:` (or `local:`) to run that request only on the local model.
+ **Budget**: `routing.budget` paces Claude over the week (a share for briefings and fallbacks, a share for reviews, an even daily pace with a one-day head start), and recalibrates when Claude reports its weekly limit. If a review is not possible (budget, outage), the answer says it was not checked by the decider.
+ **Subscriptions are for personal use**: `anthropic.backend: claude_code` uses your Claude Pro/Max login through `claude -p`; a product for other people must use an API key (`anthropic.backend: api`). ChatGPT runs through `codex exec` with your ChatGPT plan.

#### Behaviour

ORION behaves like Claude: helpful, direct, concise and honest about what it cannot do. What the owner asks for on their own PC and accounts is done as asked, without lecturing; reversible steps are decided on its own, and only irreversible ones (deleting, sending to others, payments, system changes) are confirmed first. A refusal by Claude is final and is not passed on to another model.

#### Memory, profile and learning

+ **Profile** (`profile`, `data/profile.json`): after each conversation the local model picks out lasting preferences and facts (apps and services, people, how you want things done) and the topic, in the background. Topics are counted by time of day as habits, so ORION fills in what you leave open the way you would want and offers what you usually want at that time. "Zapamatuj si, že ..." stores a fact word for word; "zapomeň, že ..." removes it.
+ **Long-term memory** (`profile.memory`, `data/memory.jsonl`): every conversation is kept, and the most related earlier ones are given to ORION with each new request, across restarts.
+ **Lessons** (`profile.lessons`): failed tasks, crashes and you saying the previous answer was wrong become short lessons that ORION follows from then on.
+ **Learning from the decider**: every answer the decider writes or corrects, and every local answer it approves, is saved in `data/distill/`. The local model is shown the most similar earlier corrections as worked examples (`recall_examples`), and after a few hundred, `python finetune/train_lora.py` fine-tunes it on the PC (Unsloth LoRA, 4-bit, about 30 to 60 minutes on an RTX 4060) and registers it in Ollama as `orion-local`. Approval rates per stage are in `data/distill/local_stats.json`; once a stage is reliable, only `spot_check_rate` of its answers is reviewed.
+ All of it stays on the PC, and ORION Hub can edit it while ORION runs (the files are reloaded when they change).

#### Expert models on demand

All expert models can be installed (`local_deployment: full`), but none is loaded at start (`lazy_loading`): a model is loaded when a task needs it, kept in RAM up to `max_ram_gb`, and unloaded when room is needed or after `idle_unload_minutes`. Stable Diffusion is shared by text-to-image and ControlNet and runs in fp16, and the local LLM is unloaded from the GPU before an expert model runs. `models_dirs` splits the models over an SSD and an HDD (first load about 2 to 5 s from an NVMe SSD, 20 to 40 s from an HDD). `GET /loaded` on the model server shows what is in RAM.

#### Online fallbacks

A task with no downloaded local model, or whose model fails, runs online (`online`): the leading model handles images, OCR, documents and text tasks (or the local vision model when there is no subscription), Edge TTS speaks for free, and Hugging Face Inference Providers handle the rest only with `online.allow_paid: true`, because they are paid.

For a fully offline setup use `configs/config.local.yaml`. The web client reads `VITE_HUGGINGGPT_BASE_URL`, `VITE_CHAT_GPT_URL`, `VITE_CHAT_GPT_LLM`, `VITE_ASSISTANT_NAME` and `VITE_LANGUAGE` from `web/.env.local`.

#### Connected apps

ORION can use your apps (`apps` in `configs/config.pc.yaml`, code in `server/apps/`): music (Spotify, or any player through the Windows media controls), Google Calendar and Outlook calendar, spreadsheets attached to e-mails turned into calendar events, reading Gmail and Outlook mail, Microsoft 365 (OneDrive, To Do, Excel, Word, PowerPoint), Google Workspace (Drive, Docs, Sheets, Slides) and opening apps on Windows. The planner gets one task per app (`music-control`, `calendar`, `email-to-calendar`, `email`, `onedrive`, `todo`, `excel`, `word`, `powerpoint`, `google-drive`, `google-sheets`, `google-docs`, `google-slides`, `open-app`); the LLM (stage `app_command`, Claude by default) only turns the request into a strict JSON command, and the code carries it out through the app's API, checks dates, never guesses which event to change, and never creates the same event twice.

Sign in once on the PC: `python apps_setup.py login google`, `login microsoft`, `login spotify`, then `python apps_setup.py check`. Step-by-step setup: [APPS_GUIDE.md](APPS_GUIDE.md) (English), [APPS_NAVOD.md](APPS_NAVOD.md) (Czech). The apps answer in the top-level `language` (`cs` by default, or `en`) and understand commands in both languages. Tests: `python -m pytest tests` in `server`.

#### Modes: game, school, work, night

ORION has notification modes (`modes` in `configs/config.pc.yaml`, code in `server/modes/`). Each mode says where ORION's notifications go: a Windows notification on the PC, a push to the iPhone (free ntfy app), both, a summary when the mode ends, or nowhere. Game mode turns on by itself when a program you marked as a game starts ("tohle je hra" while it runs, or `python modes_setup.py add hra.exe`): notifications go to the phone, the local model leaves the GPU, expert models run online, background work waits, the High performance power plan and a higher game priority are set, and listed apps close; everything is put back when the game ends (also after a crash). School mode follows a two-week timetable or a command ("jsem ve škole do 14:30"), work mode follows shift events in the calendar, night mode a schedule. Setup: [MODES_NAVOD.md](MODES_NAVOD.md) (Czech), [MODES_GUIDE.md](MODES_GUIDE.md) (English).

**iCloud and iPhone** (tasks `icloud-photos`, `icloud-drive`, `contacts`, `iphone-notifications`, `iphone-send`, `phone-call`, and `icloud` as a calendar): iCloud Calendar and Contacts over CalDAV/CardDAV with an app-specific password (`python apps_setup.py login icloud`), photos and iCloud Drive through the iCloud for Windows folders, texts, calls and notifications through Microsoft Phone Link, and Apple Shortcuts through `server/iphone_bridge.py`. Texts are sent only after you confirm. What works and what Apple does not allow: [ICLOUD_IPHONE_NAVOD.md](ICLOUD_IPHONE_NAVOD.md) (Czech), [ICLOUD_IPHONE_GUIDE.md](ICLOUD_IPHONE_GUIDE.md) (English).

**PC control** (`pc_control` in `config.pc.yaml`): files and folders, programs, sound, brightness, Wi-Fi, power, display and Windows settings, clipboard, screenshots, commands, and any app through the screen with mouse and keyboard. Reversible steps run on their own and can be undone ("vrať to"); irreversible ones wait for "ano <code>" from the PC or the iPhone; with `system_access: full` it also changes Windows itself (registry, services, drivers) after a restore point; every step is logged. A performance monitor keeps the PC stable, offers by voice and on the phone to save and close apps when the PC is overloaded, and gives way to game mode. Check it on the PC with `python pc_selftest.py`. Guide: [PC_NAVOD.md](PC_NAVOD.md) (Czech), [PC_GUIDE.md](PC_GUIDE.md) (English).

**ORION Hub** (`hub/`, formerly Jarvis Hub; the assistant is now named ORION, changeable in settings): one app for every setting above, with status, sign-ins, the PC action log with undo, iPhone access, updates and backups of the settings, in an animated space-themed window. Open the "ORION Hub" shortcut or run `pythonw hub/hub.py`. See [hub/README.md](hub/README.md).

ORION can also write to and call the iPhone (`comms` in `configs/config.pc.yaml`, code in `server/comms/`): a Telegram bot of your own for two-way chat with text and voice messages (speech recognized on the PC with faster-whisper, answers spoken with Edge TTS), "📞 ORION volá" pushes (the name is `assistant_name`) that open a hands-free voice call page in Safari (through Tailscale, only your devices), a morning briefing, calendar reminders, important e-mails, PC alerts, and reminders or calls you ask for ("zavolej mi v 6:45"). Suggestions that need your yes (PC control: an overloaded PC, a frozen app) come to the phone with ✅/❌ buttons and by voice, and a bare "ano" answers them. The modes decide where messages go and whether ORION may call. Real phone calls through Twilio are paid and off by default. Setup: [KOMUNIKACE_NAVOD.md](KOMUNIKACE_NAVOD.md) (Czech), `python comms_setup.py telegram|call|test`.

Now you can access ORION's services by the Web API. 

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

We provide a user-friendly web page. After starting `awesome_chat.py` in a server mode, you can run the commands to communicate with ORION in your browser:
 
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

You can also run ORION more easily in CLI mode:

```bash
cd server
python awesome_chat.py --config configs/config.default.yaml --mode cli
```

Examples of CLI mode:

```
Welcome to ORION! A collaborative system that consists of an LLM as the controller and numerous expert models as collaborative executors. ORION can plan tasks, schedule Hugging Face models, generate friendly responses based on your requests, and help you with many things. Please enter your request (`exit` to exit).
[ User ]: Given a collection of image A: /examples/a.jpg, B: /examples/b.jpg, C: /examples/c.jpg, please tell me how many zebras in these picture?
[ ORION ]: Based on your request, I have used several models to process the images you provided. For the image A: /examples/a.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "a cat sitting on a window sill looking out". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/a3dc.jpg', which contains two objects with labels 'potted plant' and 'cat'. For the image B: /examples/b.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "two zebras standing in a field of dry grass". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/f5df.jpg', which contains three objects with labels 'zebra'. For the image C: /examples/c.jpg, I used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text "a zebra standing in a field of tall grass". Then I used the object-detection model facebook/detr-resnet-50 to generate the image with predicted box '/images/69c7.jpg', which contains one object with label 'zebra'. Finally, I used the canny-control model canny-control to generate the image '/images/7e18.png' based on the image /examples/f.jpg. Therefore, there are four zebras in these pictures. Is there anything else I can help you with?
[ User ]: Please answer all the named entities in the sentence: Iron Man is a superhero appearing in American comic books published by Marvel Comics. The character was co-created by writer and editor Stan Lee, developed by scripter Larry Lieber, and designed by artists Don Heck and Jack Kirby.
[ ORION ]: Sure, I understand your request. Based on the inference results of the models, I will answer your request step by step. Firstly, I used the token-classification model dslim/bert-base-NER to recognize the named entities in the sentence. The inference result is that the named entities are Iron Man, Stan Lee, Larry Lieber, Don Heck and Jack Kirby. Then, I used the question-answering model deepset/roberta-base-squad2 to answer your request. The inference result is that there is no output since the context cannot be empty. Therefore, I cannot make it. I hope this answer your request. Is there anything else I can help you with?
[ User ]: Please generate a canny image based on /examples/f.jpg
[ ORION ]: Sure. I have generated a canny image based on /examples/f.jpg. To do this, I first used the image-to-text model nlpconnect/vit-gpt2-image-captioning to generate the text description of the image, which is "a herd of giraffes and zebras grazing in a field". Then I used the canny-control model to generate the canny image of the original image, which is stored in the path "/images/1ea2.png". Finally, I used the canny-text-to-image model lllyasviel/sd-controlnet-canny to generate the canny image based on the text description and the canny image, which is stored in the path "/images/ba66.png". Do you need anything else?
```


## Configuration

The recommended configuration file is `server/configs/config.pc.yaml` (every key is commented there); `config.local.yaml` is fully offline, and `config.default.yaml` and `config.lite.yaml` are the upstream layouts with ORION's sections added. The main keys:

+ `assistant_name`, `language`: the assistant's name (ORION) and language (`cs` or `en`).
+ `subscriptions`, `primary_provider`, `routing` (`style`, `decider`, `advise_stages`, `lead_stages`, `budget`, `learning`): who does what, see [How ORION works](#how-orion-works).
+ `anthropic`, `chatgpt`, `local`: the Claude backend (`claude_code` or `api`), ChatGPT through the Codex CLI, and the local LLM server (Ollama, `model: auto`).
+ `profile`: preferences, habits, long-term memory and lessons.
+ `online`: online fallbacks for tasks without a local model (`allow_paid` for paid services).
+ `inference_mode` (`local`, `huggingface` or `hybrid`) and `local_deployment` (`minimal`, `standard` or `full`): where the expert models run and which are registered. With `lazy_loading`, `full` runs on 16 GB RAM, because models are loaded only on demand.
+ `models_dirs`, `lazy_loading`: model folders (SSD first) and on-demand loading limits.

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
