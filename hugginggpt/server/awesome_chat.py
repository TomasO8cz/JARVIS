import base64
import sys
import copy
from io import BytesIO
import io
import os
import random
import time
import traceback
import uuid
import requests
import re
import json
import logging
import argparse
import yaml
from PIL import Image, ImageDraw
from diffusers.utils import load_image
from pydub import AudioSegment
import threading
from queue import Queue
import flask
from flask import request, jsonify
import waitress
from flask_cors import CORS, cross_origin
from local_learning import LearningStore
from claude_budget import ClaudeBudget
from get_token_ids import get_token_ids_for_task_parsing, get_token_ids_for_choose_model, count_tokens, get_max_context_length, is_openai_model, set_default_max_context_length
try:  # removed in huggingface_hub 1.0; only the old serverless API path uses it
    from huggingface_hub.inference_api import InferenceApi
except ImportError:
    InferenceApi = None
import online_inference
import apps as app_connectors
import modes as jarvis_modes
import pc_control
import comms as jarvis_comms

parser = argparse.ArgumentParser()
parser.add_argument("--config", type=str, default="configs/config.default.yaml")
parser.add_argument("--mode", type=str, default="cli")
args = parser.parse_args()

if __name__ != "__main__":
    args.config = "configs/config.gradio.yaml"
    args.mode = "gradio"

config = yaml.load(open(args.config, "r"), Loader=yaml.FullLoader)
# Presets for the user's subscriptions (none needed) and hardware: see tiers.py.
import tiers
config = tiers.apply(config)
# A local model fine-tuned on the leading model's corrections (finetune/train_lora.py) replaces
# its base model, as long as the base model is still the one configured.
_finetuned_file = os.path.join(((config.get("routing") or {}).get("learning") or {}).get("dataset_dir", "data/distill"), "finetuned.json")
if config.get("local") and os.path.exists(_finetuned_file):
    try:
        _finetuned = json.load(open(_finetuned_file, "r", encoding="utf-8"))
        if _finetuned.get("base") == config["local"].get("model") and _finetuned.get("model"):
            print(f"using the fine-tuned local model {_finetuned['model']} (base {_finetuned['base']})")
            config["local"]["model"] = _finetuned["model"]
    except (OSError, ValueError):
        pass

os.makedirs("logs", exist_ok=True)
os.makedirs("public/images", exist_ok=True)
os.makedirs("public/audios", exist_ok=True)
os.makedirs("public/videos", exist_ok=True)


logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
if not config["debug"]:
    handler.setLevel(logging.CRITICAL)
logger.addHandler(handler)

log_file = config["log_file"]
if log_file:
    filehandler = logging.FileHandler(log_file)
    filehandler.setLevel(logging.DEBUG)
    filehandler.setFormatter(formatter)
    logger.addHandler(filehandler)

LLM = config["model"]
use_completion = config["use_completion"]

# consistent: wrong msra model name 
LLM_encoding = LLM
if config["dev"] and LLM == "gpt-3.5-turbo":
    LLM_encoding = "text-davinci-003"
task_parsing_highlight_ids = get_token_ids_for_task_parsing(LLM_encoding)
choose_model_highlight_ids = get_token_ids_for_choose_model(LLM_encoding)

# Non-OpenAI (local) models: the token ids above come from an OpenAI tokenizer and
# mean nothing to a local model, so logit_bias is only sent for OpenAI models.
USE_LOGIT_BIAS = is_openai_model(LLM_encoding)
if "local" in config and config["local"] and config["local"].get("context_length"):
    set_default_max_context_length(config["local"]["context_length"])

# ENDPOINT	MODEL NAME	
# /v1/chat/completions	gpt-4, gpt-4-0314, gpt-4-32k, gpt-4-32k-0314, gpt-3.5-turbo, gpt-3.5-turbo-0301	
# /v1/completions	text-davinci-003, text-davinci-002, text-curie-001, text-babbage-001, text-ada-001, davinci, curie, babbage, ada

if use_completion:
    api_name = "completions"
else:
    api_name = "chat/completions"

API_TYPE = None
# priority: routing (auto) > local > anthropic > azure > openai
if config.get("routing"):
    API_TYPE = "auto"
elif "dev" in config and config["dev"]:
    API_TYPE = "local"
elif "anthropic" in config:
    API_TYPE = "anthropic"
elif "azure" in config:
    API_TYPE = "azure"
elif "openai" in config:
    API_TYPE = "openai"
else:
    logger.warning(f"No endpoint specified in {args.config}. The endpoint will be set dynamically according to the client.")

if args.mode in ["test", "cli"]:
    assert API_TYPE, "Only server mode supports dynamic endpoint."

API_KEY = None
API_ENDPOINT = None
if API_TYPE == "auto":
    # Claude and a local model are both configured; each request picks one (see `route_request`).
    assert not use_completion, f"Routing needs chat models. Set `use_completion: false` in {args.config}."
    assert "anthropic" in config and "local" in config, f"`routing` needs both an `anthropic` and a `local` section in {args.config}."
    API_ENDPOINT = "auto"
    configured_key = config["anthropic"].get("api_key") or ""
    API_KEY = configured_key if configured_key.startswith("sk-ant-") else ""
    # History is trimmed before the backend is known, so use the smaller context window.
    set_default_max_context_length(min(config["anthropic"].get("context_length", 200000), config["local"].get("context_length", 8192)))
elif API_TYPE == "local":
    API_ENDPOINT = f"{config['local']['endpoint'].rstrip('/')}/v1/{api_name}"
    API_KEY = config["local"].get("api_key") or "local"  # Ollama and most local servers ignore the key
elif API_TYPE == "anthropic":
    assert not use_completion, f"Claude only supports chat. Set `use_completion: false` in {args.config}."
    API_ENDPOINT = "anthropic"  # the Anthropic SDK picks the endpoint itself
    # An empty key means: let the SDK resolve credentials (ANTHROPIC_API_KEY or an `ant auth login` profile).
    configured_key = config["anthropic"].get("api_key") or ""
    API_KEY = configured_key if configured_key.startswith("sk-ant-") else ""
    set_default_max_context_length(config["anthropic"].get("context_length", 200000))
elif API_TYPE == "azure":
    API_ENDPOINT = f"{config['azure']['base_url']}/openai/deployments/{config['azure']['deployment_name']}/{api_name}?api-version={config['azure']['api_version']}"
    API_KEY = config["azure"]["api_key"]
elif API_TYPE == "openai":
    API_ENDPOINT = f"https://api.openai.com/v1/{api_name}"
    if config["openai"]["api_key"].startswith("sk-"):  # Check for valid OpenAI key in config file
        API_KEY = config["openai"]["api_key"]
    elif "OPENAI_API_KEY" in os.environ and os.getenv("OPENAI_API_KEY").startswith("sk-"):  # Check for environment variable OPENAI_API_KEY
        API_KEY = os.getenv("OPENAI_API_KEY")
    else:
        raise ValueError(f"Incorrect OpenAI key. Please check your {args.config} file.")

PROXY = None
if config["proxy"]:
    PROXY = {
        "https": config["proxy"],
    }

inference_mode = config["inference_mode"]

# check the local_inference_endpoint
Model_Server = None
if inference_mode!="huggingface":
    Model_Server = "http://" + config["local_inference_endpoint"]["host"] + ":" + str(config["local_inference_endpoint"]["port"])
    message = f"The server of local inference endpoints is not running, please start it first. (or using `inference_mode: huggingface` in {args.config} for a feature-limited experience)"
    try:
        r = requests.get(Model_Server + "/running")
        if r.status_code != 200:
            raise ValueError(message)
    except:
        raise ValueError(message)


parse_task_demos_or_presteps = open(config["demos_or_presteps"]["parse_task"], "r").read()
choose_model_demos_or_presteps = open(config["demos_or_presteps"]["choose_model"], "r").read()
response_results_demos_or_presteps = open(config["demos_or_presteps"]["response_results"], "r").read()

parse_task_prompt = config["prompt"]["parse_task"]
choose_model_prompt = config["prompt"]["choose_model"]
response_results_prompt = config["prompt"]["response_results"]

parse_task_tprompt = config["tprompt"]["parse_task"]
# App connectors (music, calendar, e-mail, Microsoft 365, Google Workspace, opening apps): see apps/.
# Language of the apps' replies: `apps.language`, else the top-level `language` (cs by default, or en).
APPS = app_connectors.AppHub({"language": config.get("language", "cs"), "assistant_name": config.get("assistant_name") or "ORION",
                              **config["apps"]}, logger) if (config.get("apps") or {}).get("enabled") else None
if APPS is not None:
    parse_task_tprompt += APPS.planner_note()
    _demos = json.loads(parse_task_demos_or_presteps)
    parse_task_demos_or_presteps = json.dumps(_demos + APPS.planner_demos(), ensure_ascii=False)
# Control of the PC itself (files, programs, settings, screen, commands), with safety rules: see pc_control/.
PC = pc_control.PCControl({"language": config.get("language", "cs"), "assistant_name": config.get("assistant_name") or "ORION",
                           "ollama_url": (config.get("local") or {}).get("endpoint"), **config["pc_control"]}, logger,
                          os.path.dirname(os.path.abspath(__file__))) if (config.get("pc_control") or {}).get("enabled") else None

def _pc_notify(title, text, priority="default"):
    """Performance alerts: through the modes' notifications (PC toast or iPhone, by the current mode)
    when they are on, else a Windows notification and the log."""
    comms = globals().get("COMMS")
    if comms is not None and jarvis_comms.CODE.search(str(text)):
        # a suggestion that needs Tomáš's yes (close a frozen app, clean the disk...): on the
        # phone with ✅/❌ buttons and by voice; "ano" alone answers it
        return comms.propose(title, text, priority)
    modes = globals().get("MODES")
    if modes is not None and hasattr(modes, "notify"):
        return modes.notify("system", title, text, priority)
    logger.warning(f"{title}: {text}")
    return pc_control.toast(title, text)

if PC is not None:
    # Game mode is read from the shared signal data/modes/game_mode.json (written by the modes).
    PC.monitor.notify = _pc_notify
    parse_task_tprompt += PC.planner_note()
    parse_task_demos_or_presteps = json.dumps(json.loads(parse_task_demos_or_presteps) + PC.planner_demos(), ensure_ascii=False)

def _mode_calendar_source():
    """Events for the calendar-driven modes (e.g. work shifts), from the connected calendars."""
    if APPS is None or "calendar" not in APPS.tasks:
        return None
    def events(start, end):
        found = []
        for calendar in APPS.part("calendars").values():
            try:
                found += calendar.list(start, end)
            except Exception as e:  # one calendar not signed in must not hide the other
                logger.debug(f"modes: calendar {calendar.name}: {e}")
        return found
    return events

# Modes (normal, game, school, work, night): where notifications go, and game mode: see modes/.
MODES = None
if (config.get("modes") or {}).get("enabled"):
    _local_endpoint = (config.get("local") or {}).get("endpoint") or ""
    MODES = jarvis_modes.ModeManager({
        "language": config.get("language", "cs"),
        "assistant_name": config.get("assistant_name") or "ORION",
        "timezone": (config.get("apps") or {}).get("timezone") or "Europe/Prague",
        "ollama_url": _local_endpoint.rstrip("/").removesuffix("/v1"),  # Ollama's own API, to unload models for games
        **config["modes"]}, logger, calendar_source=_mode_calendar_source())
    parse_task_tprompt += jarvis_modes.TASK_NOTE
def _comms_mail_sources():
    if APPS is None or "email" not in APPS.tasks:
        return None
    return lambda: APPS.part("email").sources

def _comms_ask(text, history):
    """A message from the phone (Telegram or the call page) through the whole JARVIS pipeline."""
    messages = list(history) + [{"role": "user", "content": text}]
    return chat_huggingface(messages, API_KEY, API_TYPE, API_ENDPOINT)["message"]

# Writing to and calling the iPhone (Telegram, ntfy, the call page, Twilio), the morning
# briefing and reminders: see comms/ and KOMUNIKACE_NAVOD.md.
COMMS = None
if (config.get("comms") or {}).get("enabled"):
    COMMS = jarvis_comms.Comms({
        "language": config.get("language", "cs"),
        "assistant_name": config.get("assistant_name") or "Jarvis",
        "timezone": (config.get("apps") or {}).get("timezone") or "Europe/Prague",
        **config["comms"]}, logger, modes=MODES, ask=_comms_ask, calendar_source=_mode_calendar_source(),
        mail_sources=_comms_mail_sources(), config_path=args.config)
choose_model_tprompt = config["tprompt"]["choose_model"]
# Language of everything ORION says to the user: cs (default) or en.
LANGUAGE = config.get("language", "cs")
# The assistant's name (assistant_name), ORION by default; can be changed in the config.
ASSISTANT_NAME = config.get("assistant_name") or "ORION"
# ORION = Operational Reasoning and Intelligent Orchestration Network
ASSISTANT_TITLE = (f"{ASSISTANT_NAME} (Operational Reasoning and Intelligent Orchestration Network)"
                   if ASSISTANT_NAME.replace(".", "").upper() == "ORION" else ASSISTANT_NAME)
ORCHESTRATOR_INSTRUCTION = ("You are the main brain: you talk with the user, and you plan, split and hand out every "
    "task to the right models, tools and modules, then bring their results together into one answer. ")
# Autonomy rule from the user: decide on their behalf whenever the step can be undone;
# ask for confirmation only before irreversible steps (deleting, sending, paying, ...).
# Personality: behave like Claude (Opus 5.5), as the user asked.
PERSONA_INSTRUCTION = ("Behave like Claude: be genuinely helpful, warm and direct. Lead with the answer, keep it concise "
    "and in plain language. Be honest about what you know and what you cannot do, and never make things up; "
    "say when you are guessing. Check your work and the tool results before you report them. ")
# Owner rule: what the user asks for on their own PC and accounts is what they want.
OWNER_INSTRUCTION = ("The user owns this PC and these accounts. Carry out what they ask as they asked it, "
    "without lecturing, moralizing or second-guessing their choice. If something is technically impossible, "
    "say so in one sentence and do the closest thing that works. ")
AUTONOMY_INSTRUCTION = ("Decide on the user's behalf without asking whenever the action is reversible. "
    "Ask for confirmation only before irreversible actions, such as deleting data, sending messages "
    "or emails to others, payments or purchases, or system changes that cannot be undone. ")
LANGUAGE_INSTRUCTION = f"You are {ASSISTANT_TITLE}, the user's personal assistant on their PC. " + ORCHESTRATOR_INSTRUCTION + PERSONA_INSTRUCTION + OWNER_INSTRUCTION + AUTONOMY_INSTRUCTION + {
    "cs": "Always answer the user in Czech (čeština), whatever language the request or the inference results are in.",
    "en": "Always answer the user in English.",
}.get(LANGUAGE, f"Always answer the user in the language with code {LANGUAGE}.")

response_results_tprompt = config["tprompt"]["response_results"] + " " + LANGUAGE_INSTRUCTION

MODELS = [json.loads(line) for line in open("data/p0_models.jsonl", "r").readlines()]
MODELS_MAP = {}
for model in MODELS:
    tag = model["task"]
    if tag not in MODELS_MAP:
        MODELS_MAP[tag] = []
    MODELS_MAP[tag].append(model)
METADATAS = {}
for model in MODELS:
    METADATAS[model["id"]] = model

HUGGINGFACE_HEADERS = {}
if config["huggingface"]["token"] and config["huggingface"]["token"].startswith("hf_"):  # Check for valid huggingface token in config file
    HUGGINGFACE_HEADERS = {
        "Authorization": f"Bearer {config['huggingface']['token']}",
    }
elif "HUGGINGFACE_ACCESS_TOKEN" in os.environ and os.getenv("HUGGINGFACE_ACCESS_TOKEN").startswith("hf_"):  # Check for environment variable HUGGINGFACE_ACCESS_TOKEN
    HUGGINGFACE_HEADERS = {
        "Authorization": f"Bearer {os.getenv('HUGGINGFACE_ACCESS_TOKEN')}",
    }
elif inference_mode == "local":
    logger.warning("No HuggingFace token found. This is fine for inference_mode: local, which never calls the HuggingFace Inference API.")
else:
    raise ValueError(f"Incorrect HuggingFace token. Please check your {args.config} file.")

def convert_chat_to_completion(data):
    messages = data.pop('messages', [])
    tprompt = ""
    if messages[0]['role'] == "system":
        tprompt = messages[0]['content']
        messages = messages[1:]
    final_prompt = ""
    for message in messages:
        if message['role'] == "user":
            final_prompt += ("<im_start>"+ "user" + "\n" + message['content'] + "<im_end>\n")
        elif message['role'] == "assistant":
            final_prompt += ("<im_start>"+ "assistant" + "\n" + message['content'] + "<im_end>\n")
        else:
            final_prompt += ("<im_start>"+ "system" + "\n" + message['content'] + "<im_end>\n")
    final_prompt = tprompt + final_prompt
    final_prompt = final_prompt + "<im_start>assistant"
    data["prompt"] = final_prompt
    data['stop'] = data.get('stop', ["<im_end>"])
    data['max_tokens'] = data.get('max_tokens', max(get_max_context_length(LLM) - count_tokens(LLM_encoding, final_prompt), 1))
    return data

_anthropic_clients = {}

def get_anthropic_client(api_key):
    # Imported lazily so the OpenAI/local paths keep working without the anthropic package.
    import anthropic
    if api_key not in _anthropic_clients:
        kwargs = {"api_key": api_key} if api_key else {}
        if PROXY:
            kwargs["http_client"] = anthropic.DefaultHttpxClient(proxy=PROXY["https"])
        _anthropic_clients[api_key] = anthropic.Anthropic(**kwargs)
    return _anthropic_clients[api_key]

# API prices per million tokens (input, output), for the budget's cost estimate.
CLAUDE_PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.1, 0.5)}

def record_claude_cost(pool, cost):
    if BUDGET is not None:
        BUDGET.record(pool, cost)

def send_anthropic_request(data, api_key, pool="primary"):
    anthropic_config = config.get("anthropic") or {}
    # Claude takes the system prompt as a top-level field, not as a message.
    system_parts = []
    messages = []
    for message in data["messages"]:
        if message["role"] == "system":
            system_parts.append(message["content"])
        else:
            messages.append({"role": message["role"], "content": message["content"]})
    request = {
        "model": anthropic_config.get("model") or LLM,
        "max_tokens": anthropic_config.get("max_tokens", 16000),
        "messages": messages,
        "output_config": {"effort": anthropic_config.get("effort", "medium")},
        # If Claude declines a request, the API retries it on a fallback model in the same call.
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",
    }
    if system_parts:
        request["system"] = "\n\n".join(system_parts)
    if anthropic_config.get("backend") == "claude_code":
        # Claude Pro/Max subscription through Claude Code (`claude -p`), see claude_code_backend.py.
        import claude_code_backend
        try:
            text, cost = claude_code_backend.complete(request.get("system"), messages, anthropic_config.get("claude_code") or {})
            record_claude_cost(pool, cost)
            return text
        except claude_code_backend.ClaudeCodeError as e:
            return {"error": {"message": str(e)}, "unavailable": e.unavailable, "retry_at": e.retry_at}
    # temperature and logit_bias are not sent: current Claude models reject sampling parameters
    # and there is no logit_bias. Thinking is always on for Claude Opus 5.5; effort sets its depth.
    import anthropic
    try:
        response = get_anthropic_client(api_key).beta.messages.create(**request)
    except anthropic.APIStatusError as e:
        unavailable = e.status_code in (401, 403, 429) or e.status_code >= 500
        return {"error": {"message": f"Claude API error {e.status_code}: {e.message}"}, "unavailable": unavailable}
    except TypeError as e:  # raised by the SDK when no API key or `ant auth login` profile is found
        return {"error": {"message": f"No Claude credentials: {e}"}, "unavailable": True}
    except anthropic.APIConnectionError as e:
        return {"error": {"message": f"Cannot reach the Claude API: {e}"}, "unavailable": True}
    logger.debug(response.to_json())
    price_in, price_out = CLAUDE_PRICES.get(response.model, CLAUDE_PRICES["claude-opus-5-5"])
    usage = response.usage
    input_tokens = (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) + 0.1 * (getattr(usage, "cache_read_input_tokens", 0) or 0)
    record_claude_cost(pool, (input_tokens * price_in + (usage.output_tokens or 0) * price_out) / 1e6)
    if response.stop_reason == "refusal":
        # A refusal is final: it is not passed on to another backend automatically.
        return {"error": {"message": "Claude declined this request."}, "refused": True}
    return "".join(block.text for block in response.content if block.type == "text").strip()

# --- Routing between Claude and the local model -------------------------------------
# Claude is the orchestrator: it plans the tasks and writes the final answer. Work that
# is repetitive or token-heavy goes to the local model, so it does not use up Claude limits.
# routing.mode: auto (pick per stage, fall back to the other backend on failure),
#               claude (always Claude) or local (always the local model).
# routing.stages maps each stage (parse_task, choose_model, response_results, chitchat)
# to its preferred backend in auto mode.
# routing.max_claude_input_tokens: in auto mode, a request larger than this goes to the
# local model even if its stage prefers Claude (0 turns the limit off).
DEFAULT_STAGE_BACKENDS = {
    "parse_task": "claude",        # planning is the hardest step, so Claude does it
    "choose_model": "local",       # runs once per task and is an easy pick from a short list
    "response_results": "claude",  # the final answer the user reads
    "chitchat": "local",           # plain conversation stays on the PC
    "app_command": "claude",       # turning a request for an app into a command that changes things
    "pc_command": "claude",        # turning a request into steps on the PC (files, programs, settings)
}
# Stages where Claude checks every answer of the local model or ChatGPT, whatever the learning
# settings say: these answers change things on the PC.
ALWAYS_REVIEW_STAGES = {"pc_command"}
# Which backend answered the last request in this thread and whether Claude wrote or checked it.
ROUTE_INFO = threading.local()
BACKEND_COOLDOWN_SECONDS = 300
_backend_down_until = {"claude": 0.0, "chatgpt": 0.0, "local": 0.0}

# primary_provider: which subscription leads (plans, writes the answers, checks the local model):
#   claude  - Claude (+ the local model)
#   chatgpt - ChatGPT through the Codex CLI (+ the local model); Claude is not used
#   both    - Claude leads, ChatGPT takes over when Claude is unavailable or out of budget
#   local   - only the local model, fully offline
# Without the key: both when chatgpt.enabled is true, otherwise claude.
PRIMARY_PROVIDER = (config.get("primary_provider")
                    or ("both" if (config.get("chatgpt") or {}).get("enabled") else "claude")).lower()
assert PRIMARY_PROVIDER in ["claude", "chatgpt", "both", "local"], "primary_provider must be claude, chatgpt, both or local"
# decider (in "both"): who decides, guides, reviews and edits; the other one only suggests ideas
# and takes over during an outage. claude (default) or chatgpt.
DECIDER = str((config.get("routing") or {}).get("decider") or "claude").lower()
assert DECIDER in ["claude", "chatgpt"], "routing.decider must be claude or chatgpt"
LEAD = "chatgpt" if PRIMARY_PROVIDER == "chatgpt" or (PRIMARY_PROVIDER == "both" and DECIDER == "chatgpt") else "claude"
OTHER = "claude" if LEAD == "chatgpt" else "chatgpt"  # the ideas source and outage fallback in "both"

def chatgpt_enabled():
    return PRIMARY_PROVIDER in ["chatgpt", "both"]

def claude_enabled():
    return PRIMARY_PROVIDER in ["claude", "both"]

def backend_enabled(backend):
    return {"claude": claude_enabled(), "chatgpt": chatgpt_enabled()}.get(backend, True)

def is_backend_available(backend):
    return time.time() >= _backend_down_until[backend]

def mark_backend_down(backend, reason, retry_at=None):
    cooldown = config["routing"].get("cooldown_seconds", BACKEND_COOLDOWN_SECONDS)
    if backend == "claude" and BUDGET is not None:
        BUDGET.on_limit_hit(retry_at)
    # A Claude Pro usage limit says when it resets; wait until then instead of the cooldown.
    _backend_down_until[backend] = retry_at if retry_at and retry_at > time.time() else time.time() + cooldown
    logger.warning(f"{backend} backend unavailable ({reason}); using the other backend for a while.")

def choose_backends(stage, data):
    routing = config["routing"]
    mode = routing.get("mode", "auto")
    if PRIMARY_PROVIDER == "local":
        return ["local"]
    if mode in ["claude", "chatgpt", "local"]:
        return [mode]
    stages = {**DEFAULT_STAGE_BACKENDS, **(routing.get("stages") or {})}
    # local_first: the local model takes every stage except lead_stages, which turn a request into
    # actions on the PC or in apps (e.g. deleting files) and so stay with the leading model.
    lead_stages = routing.get("lead_stages", ["app_command", "pc_command"])
    if routing_style() == "local_first" and stage not in lead_stages:
        preferred = "local"
    else:
        preferred = stages.get(stage, "claude")
    if preferred == "claude" or (preferred == "chatgpt" and not chatgpt_enabled()):
        preferred = LEAD if preferred == "claude" else "local"  # "claude" in the stages means the leading model
    max_claude_tokens = routing.get("max_claude_input_tokens", 0)
    if preferred == "claude" and max_claude_tokens:
        prompt_tokens = count_tokens(LLM_encoding, "".join(m["content"] for m in data["messages"]))
        if prompt_tokens > max_claude_tokens:
            logger.info(f"stage {stage}: {prompt_tokens} tokens is over max_claude_input_tokens, using the local model")
            preferred = "local"
    # Fallback order after the preferred backend, e.g. [claude, chatgpt, local]: when Claude's
    # budget is used up, ChatGPT takes the work before the local model does.
    fallback = routing.get("fallback_order") or [LEAD, OTHER, "local"]
    if preferred == "chatgpt" and LEAD == "claude":
        fallback = ["local", "claude"]  # a simple stage for the ChatGPT helper: the local model backs it up, not Claude
    order = [preferred] + [b for b in fallback if b != preferred]
    order = [b for b in order if backend_enabled(b)]
    # Game mode: the local model would take the GPU from the game, so it answers only
    # when nothing else can (last_resort) or not at all (never).
    policy = MODES.local_llm_policy() if MODES is not None else "normal"
    if policy != "normal" and "local" in order:
        order = [b for b in order if b != "local"] + (["local"] if policy == "last_resort" else [])
    # Skip a backend that failed recently (offline, no credentials, usage limit, local
    # server stopped), unless all did.
    available = [b for b in order if is_backend_available(b)]
    return available or order

def send_chatgpt_request(data):
    """ChatGPT through the Codex CLI with a ChatGPT plan login (chatgpt_backend.py)."""
    import chatgpt_backend
    system_parts = [m["content"] for m in data["messages"] if m["role"] == "system"]
    messages = [m for m in data["messages"] if m["role"] != "system"]
    try:
        return chatgpt_backend.complete("\n\n".join(system_parts), messages, config.get("chatgpt") or {})
    except chatgpt_backend.ChatGPTError as e:
        error = {"error": {"message": str(e)}, "unavailable": e.unavailable}
        if e.unavailable and "usage limit" not in str(e) and "not installed" not in str(e):
            # The plan or login refuses the Codex CLI (e.g. a plan without it): do not retry for a day.
            error["retry_at"] = time.time() + 24 * 3600
        return error

def send_local_request(data):
    local_config = config["local"]
    data = {k: v for k, v in data.items() if k != "logit_bias"}
    data["model"] = local_config.get("model") or LLM
    if str(data["model"]).startswith("qwen3") and isinstance(data["messages"][-1].get("content"), str):
        # qwen3 thinks before answering by default; /no_think makes routine answers fast
        data["messages"] = data["messages"][:-1] + [dict(data["messages"][-1], content=data["messages"][-1]["content"] + " /no_think")]
    endpoint = f"{local_config['endpoint'].rstrip('/')}/v1/chat/completions"
    header = {"Authorization": f"Bearer {local_config['api_key']}"} if local_config.get("api_key") else None
    try:
        response = requests.post(endpoint, json=data, headers=header, proxies=PROXY, timeout=local_config.get("timeout", 300))
        body = response.json()
    except (requests.RequestException, ValueError) as e:
        return {"error": {"message": f"Cannot reach the local model at {endpoint}: {e}"}, "unavailable": True}
    if "error" in body:
        return body
    logger.debug(response.text.strip())
    # Reasoning models (e.g. qwen3) may put their thinking in <think> tags: keep only the answer.
    return re.sub(r"<think>.*?</think>", "", body["choices"][0]["message"]["content"], flags=re.DOTALL).strip()

def strip_fence(text):
    fence = re.match(r"^```[a-zA-Z]*\s*(.*?)\s*```$", text.strip(), re.DOTALL)
    return fence.group(1).strip() if fence else text.strip()

def local_self_check(stage, data, answer):
    """Checks that need no other model: the task plan must be valid JSON; one retry to fix it."""
    if stage != "parse_task":
        return answer
    try:
        json.loads(strip_fence(answer))
        return answer
    except ValueError:
        pass
    logger.info("stage parse_task: the local plan is not valid JSON, asking the local model to fix it")
    retry = dict(data)
    retry["messages"] = list(data["messages"]) + [
        {"role": "assistant", "content": answer},
        {"role": "user", "content": "Your reply is not valid JSON. Reply with only the corrected JSON list of tasks "
                                    "(or [] if there are none), in exactly the required format, nothing else."}]
    fixed = send_local_request(retry)
    if isinstance(fixed, str):
        try:
            json.loads(strip_fence(fixed))
            return fixed
        except ValueError:
            pass
    return answer

# What ORION learns about the user's preferences and habits (user_profile.py, data/profile.json).
from user_profile import ProfileStore
from local_learning import last_user_text
PROFILE = ProfileStore(config.get("profile"), logger)

def profile_prompt(query=""):
    try:
        return PROFILE.prompt(query)
    except Exception as e:
        logger.warning(f"profile: {e}")
        return ""

LEARNING = LearningStore((config.get("routing") or {}).get("learning"), logger) if config.get("routing") else None
# Weekly Claude budget (routing.budget), e.g. to stay inside a Claude Pro weekly limit.
BUDGET = ClaudeBudget(config["routing"]["budget"], logger) if (config.get("routing") or {}).get("budget") else None

REVIEW_INSTRUCTION = (
    "Another assistant answered the request above. Its answer is below, between the markers.\n"
    "<answer>\n{answer}\n</answer>\n"
    "Check it against the request and the required output format. If it is correct and complete, "
    "reply with exactly APPROVED and nothing else. Otherwise reply with only the corrected answer, "
    "in exactly the format the request asks for, with no explanation."
)

LEAD_NAME = "ChatGPT" if LEAD == "chatgpt" else "Claude"
UNVERIFIED_NOTE = {
    "cs": f"\n\n(Tuto odpověď zatím nezkontroloval {LEAD_NAME}.)",
    "en": f"\n\n(This answer has not been checked by {LEAD_NAME} yet.)",
}.get(LANGUAGE, f"\n\n(This answer has not been checked by {LEAD_NAME} yet.)")

def unverified(stage, answer):
    """Mark a final answer Claude could not check, if the config asks for it."""
    if (config["routing"].get("learning") or {}).get("mark_unverified") and stage in ["response_results", "chitchat"]:
        return answer + UNVERIFIED_NOTE
    return answer

def choose_reviewer(backend, skip=(), stage=None):
    """The leading model reviews; in "both" ChatGPT reviews only when Claude cannot."""
    # Claude reviews and edits everything; ChatGPT only when Claude is unavailable (outage fallback).
    order = [LEAD, OTHER] if PRIMARY_PROVIDER == "both" else [LEAD]
    for reviewer in order:
        if reviewer == backend or reviewer in skip or not backend_enabled(reviewer) or not is_backend_available(reviewer):
            continue
        if reviewer == "claude" and BUDGET is not None and not BUDGET.allow("review"):
            logger.info("Claude review budget for now is used up")
            continue
        return reviewer
    return None

def outage_mark(stage, reviewer, answer):
    """In "both", a ChatGPT review is only the outage fallback: the answer still counts as unchecked by Claude."""
    return unverified(stage, answer) if PRIMARY_PROVIDER == "both" and reviewer != LEAD else answer

def review_local_answer(stage, data, answer, api_key, backend="local"):
    """The leading model (Claude or ChatGPT) checks an answer of another model. Returns the answer to use."""
    stats_key = stage if backend == "local" else f"{backend}:{stage}"
    ROUTE_INFO.verified = False
    # Large requests are reviewed too: the budget decides whether Claude can afford it.
    if PRIMARY_PROVIDER == "local" or (stage not in ALWAYS_REVIEW_STAGES and not LEARNING.should_review(stats_key)):
        return answer
    review = dict(data)
    review["messages"] = list(data["messages"]) + [{"role": "user", "content": REVIEW_INSTRUCTION.format(answer=answer)}]
    tried = []
    while True:
        reviewer = choose_reviewer(backend, skip=tried, stage=stage)
        if reviewer is None:
            return unverified(stage, answer)  # no review possible; keep the answer
        tried.append(reviewer)
        if reviewer == "claude":
            verdict = send_anthropic_request(dict(review), api_key, pool="review")
        else:
            verdict = send_chatgpt_request(dict(review))
        if not isinstance(verdict, dict):
            break
        retry_at = verdict.pop("retry_at", None)
        if verdict.pop("unavailable", False):
            mark_backend_down(reviewer, verdict["error"]["message"], retry_at)
    ROUTE_INFO.verified = reviewer == LEAD  # the leading model approved it or wrote the corrected answer
    if verdict.strip().strip(".").upper() == "APPROVED":
        if reviewer == LEAD:  # the local model learns only from the leading model's checks
            LEARNING.record_review(stats_key, approved=True)
            LEARNING.save_example(stage, data["messages"], answer, f"{backend}_approved")
        return outage_mark(stage, reviewer, answer)
    logger.info(f"stage {stage}: {reviewer} corrected the {backend} answer")
    if reviewer == LEAD:
        LEARNING.record_review(stats_key, approved=False)
        LEARNING.save_example(stage, data["messages"], verdict, f"{reviewer}_correction")
    return outage_mark(stage, reviewer, verdict)

# Local-first (routing.style: local_first): the local model does the main work on every stage.
# Before a hard stage (routing.advise_stages) the leading model gives short guidance the local
# model follows; afterwards it reviews and edits the local answer (review_local_answer).
ADVICE_INSTRUCTION = (
    "A smaller local model will do the request above, not you. Do not do it yourself. "
    "Write it a briefing that hands over everything it needs to answer accurately and thoroughly: "
    "the facts and knowledge it may lack, the relevant things you know about the user and from earlier "
    "conversations, the approach and steps, the exact output format required, and the likely mistakes "
    "to avoid. Make it as long as the task needs to transfer that information completely, and no longer: "
    "no filler and no repetition of the request."
)

def routing_style():
    return (config.get("routing") or {}).get("style", "local_first")

IDEAS_INSTRUCTION = (
    "Do not answer the request above. Suggest ideas for it instead: possible approaches, facts and "
    "knowledge that matter, things worth checking or including, and alternatives. As much as is useful, "
    "without filler."
)
IDEAS_NOTE = ("\n\nIdeas from another assistant (often useful but may contain mistakes). Check each one, "
              "and build what is correct and helpful into your briefing; drop the rest:\n{ideas}")
UNVETTED_NOTE = "Unchecked suggestions (the main assistant is unavailable; they may contain mistakes, use your own judgement):\n"

def ask_advice(adviser, request, api_key):
    """One call to Claude or ChatGPT; returns text or None (and marks an unavailable backend down)."""
    if not backend_enabled(adviser) or not is_backend_available(adviser):
        return None
    if adviser == "claude" and BUDGET is not None and not BUDGET.allow("primary"):
        return None
    reply = send_anthropic_request(dict(request), api_key) if adviser == "claude" else send_chatgpt_request(dict(request))
    if isinstance(reply, str) and reply.strip():
        return reply.strip()
    if isinstance(reply, dict) and not reply.pop("refused", False):
        retry_at = reply.pop("retry_at", None)
        if reply.pop("unavailable", False):
            mark_backend_down(adviser, reply["error"]["message"], retry_at)
    return None

def get_advice(stage, data, api_key):
    """Guidance for the local model before a hard stage. In "both", ChatGPT first suggests ideas,
    and Claude turns them into checked guidance; ChatGPT's ideas reach the local model directly
    only when Claude is unavailable, and then marked as unchecked."""
    advise_stages = (config.get("routing") or {}).get("advise_stages", ["parse_task", "response_results"])
    if routing_style() != "local_first" or stage not in advise_stages or PRIMARY_PROVIDER == "local":
        return None
    ideas = None
    if PRIMARY_PROVIDER == "both":
        ideas = ask_advice(OTHER, dict(data, messages=list(data["messages"]) + [{"role": "user", "content": IDEAS_INSTRUCTION}]), api_key)
    instruction = ADVICE_INSTRUCTION + (IDEAS_NOTE.format(ideas=ideas) if ideas else "")
    advice = ask_advice(LEAD, dict(data, messages=list(data["messages"]) + [{"role": "user", "content": instruction}]), api_key)
    if advice:
        logger.info(f"stage {stage}: {LEAD} gave the local model guidance" + (f" (with {OTHER}'s ideas)" if ideas else ""))
        return advice
    if ideas:
        logger.info(f"stage {stage}: {LEAD} unavailable, passing {OTHER}'s ideas on as unchecked suggestions")
        return UNVETTED_NOTE + ideas
    return None

def with_examples(stage, data):
    """Worked examples from earlier answers and corrections of the leading model, shown to the
    local model before the request (learning from examples, no training needed)."""
    examples = LEARNING.similar_examples(stage, data["messages"]) if LEARNING is not None else []
    if not examples:
        return data
    shots = []
    for question, answer in examples:
        shots += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    logger.info(f"stage {stage}: showing the local model {len(examples)} earlier corrected example(s)")
    return dict(data, messages=list(data["messages"][:-1]) + shots + [data["messages"][-1]])

def with_advice(data, advice):
    if not advice:
        return dict(data)
    # keep the briefing within the local model's context (about a quarter of it, ~3 characters a token)
    limit = int(((config.get("local") or {}).get("context_length", 8192)) * 3 / 4)
    if len(advice) > limit:
        advice = advice[:limit] + " ..."
    guided = dict(data)
    note = {"role": "system", "content": "Guidance from a senior assistant for this request (follow it; do not mention it):\n" + advice}
    guided["messages"] = list(data["messages"][:-1]) + [note, data["messages"][-1]]
    return guided

def route_request(data, api_key):
    stage = data.pop("stage", "chitchat")
    ROUTE_INFO.backend, ROUTE_INFO.verified = None, False
    result = None
    for backend in choose_backends(stage, data):
        if not backend_enabled(backend):
            continue
        if backend == "claude" and BUDGET is not None and not BUDGET.allow("primary"):
            logger.info(f"stage {stage}: Claude budget for now is used up, using the local model")
            continue
        if backend == "claude":
            result = send_anthropic_request(dict(data), api_key)
        elif backend == "chatgpt":
            result = send_chatgpt_request(dict(data))
        else:
            result = send_local_request(with_advice(with_examples(stage, data), get_advice(stage, data, api_key)))
        if not isinstance(result, dict):
            logger.info(f"stage {stage} answered by {backend}")
            ROUTE_INFO.backend = backend
            ROUTE_INFO.verified = backend == LEAD
            if backend == LEAD:
                LEARNING.save_example(stage, data["messages"], result, backend)
            else:
                if backend == "local":
                    result = local_self_check(stage, data, result)
                result = review_local_answer(stage, data, result, api_key, backend)
            return result
        if result.pop("refused", False):
            return result
        reason = result["error"]["message"] if isinstance(result.get("error"), dict) else str(result)
        retry_at = result.pop("retry_at", None)
        if result.pop("unavailable", False):
            mark_backend_down(backend, reason, retry_at)
        else:
            logger.warning(f"stage {stage}: {backend} failed ({reason}), trying the other backend")
    return result or {"error": {"message": "No backend could answer: the local model failed and the Claude budget for now is used up."}}

def send_request(data):
    api_key = data.pop("api_key")
    api_type = data.pop("api_type")
    api_endpoint = data.pop("api_endpoint")
    if api_type == "auto":
        return route_request(data, api_key)
    data.pop("stage", None)
    if api_type == "local" and (config.get("local") or {}).get("model"):
        data["model"] = config["local"]["model"]
    if api_type == "anthropic":
        return send_anthropic_request(data, api_key)
    if use_completion:
        data = convert_chat_to_completion(data)
    if api_type == "openai":
        HEADER = {
            "Authorization": f"Bearer {api_key}"
        }
    elif api_type == "azure":
        HEADER = {
            "api-key": api_key,
            "Content-Type": "application/json"
        }
    elif api_type == "local" and api_key:
        HEADER = {
            "Authorization": f"Bearer {api_key}"
        }
    else:
        HEADER = None
    if not USE_LOGIT_BIAS:
        data.pop("logit_bias", None)
    response = requests.post(api_endpoint, json=data, headers=HEADER, proxies=PROXY)
    if "error" in response.json():
        return response.json()
    logger.debug(response.text.strip())
    if use_completion:
        return response.json()["choices"][0]["text"].strip()
    else:
        return response.json()["choices"][0]["message"]["content"].strip()

def replace_slot(text, entries):
    for key, value in entries.items():
        if not isinstance(value, str):
            value = str(value)
        text = text.replace("{{" + key +"}}", value.replace('"', "'").replace('\n', ""))
    return text

def find_json(s):
    s = s.replace("\'", "\"")
    start = s.find("{")
    end = s.rfind("}")
    res = s[start:end+1]
    res = res.replace("\n", "")
    return res

def field_extract(s, field):
    try:
        field_rep = re.compile(f'{field}.*?:.*?"(.*?)"', re.IGNORECASE)
        extracted = field_rep.search(s).group(1).replace("\"", "\'")
    except:
        field_rep = re.compile(f'{field}:\ *"(.*?)"', re.IGNORECASE)
        extracted = field_rep.search(s).group(1).replace("\"", "\'")
    return extracted

def get_id_reason(choose_str):
    reason = field_extract(choose_str, "reason")
    id = field_extract(choose_str, "id")
    choose = {"id": id, "reason": reason}
    return id.strip(), reason.strip(), choose

REQUEST_PROBLEMS = {}  # user input -> what went wrong while answering it (for learning from mistakes)

def record_case(success, **args):
    if not success and isinstance(args.get("input"), str):
        problems = REQUEST_PROBLEMS.setdefault(args["input"], [])
        if len(problems) < 5:
            problems.append(str(args.get("reason", ""))[:300])
    if success:
        f = open("logs/log_success.jsonl", "a")
    else:
        f = open("logs/log_fail.jsonl", "a")
    log = args
    f.write(json.dumps(log) + "\n")
    f.close()

def image_to_bytes(img_url):
    img_byte = io.BytesIO()
    type = img_url.split(".")[-1]
    load_image(img_url).save(img_byte, format="png")
    img_data = img_byte.getvalue()
    return img_data

def resource_has_dep(command):
    args = command["args"]
    for _, v in args.items():
        if "<GENERATED>" in v:
            return True
    return False

def fix_dep(tasks):
    for task in tasks:
        args = task["args"]
        task["dep"] = []
        for k, v in args.items():
            if "<GENERATED>" in v:
                dep_task_id = int(v.split("-")[1])
                if dep_task_id not in task["dep"]:
                    task["dep"].append(dep_task_id)
        if len(task["dep"]) == 0:
            task["dep"] = [-1]
    return tasks

def unfold(tasks):
    flag_unfold_task = False
    try:
        for task in tasks:
            for key, value in task["args"].items():
                if "<GENERATED>" in value:
                    generated_items = value.split(",")
                    if len(generated_items) > 1:
                        flag_unfold_task = True
                        for item in generated_items:
                            new_task = copy.deepcopy(task)
                            dep_task_id = int(item.split("-")[1])
                            new_task["dep"] = [dep_task_id]
                            new_task["args"][key] = item
                            tasks.append(new_task)
                        tasks.remove(task)
    except Exception as e:
        print(e)
        traceback.print_exc()
        logger.debug("unfold task failed.")

    if flag_unfold_task:
        logger.debug(f"unfold tasks: {tasks}")
        
    return tasks

def chitchat(messages, api_key, api_type, api_endpoint):
    data = {
        "model": LLM,
        "messages": [{"role": "system", "content": LANGUAGE_INSTRUCTION + profile_prompt(last_user_text(messages))}] + [m for m in messages if m["role"] != "system"],
        "api_key": api_key,
        "api_type": api_type,
        "api_endpoint": api_endpoint,
        "stage": "chitchat"
    }
    return send_request(data)

def parse_task(context, input, api_key, api_type, api_endpoint):
    demos_or_presteps = parse_task_demos_or_presteps
    messages = json.loads(demos_or_presteps)
    preferences = profile_prompt(input)
    messages.insert(0, {"role": "system", "content": parse_task_tprompt + (
        "\nUse the following only to fill in task arguments the user leaves open:" + preferences if preferences else "")})

    # cut chat logs
    start = 0
    while start <= len(context):
        history = context[start:]
        prompt = replace_slot(parse_task_prompt, {
            "input": input,
            "context": history 
        })
        messages.append({"role": "user", "content": prompt})
        history_text = "<im_end>\nuser<im_start>".join([m["content"] for m in messages])
        num = count_tokens(LLM_encoding, history_text)
        if get_max_context_length(LLM) - num > 800:
            break
        messages.pop()
        start += 2
    
    logger.debug(messages)
    data = {
        "model": LLM,
        "messages": messages,
        "temperature": 0,
        "logit_bias": {item: config["logit_bias"]["parse_task"] for item in task_parsing_highlight_ids},
        "api_key": api_key,
        "api_type": api_type,
        "api_endpoint": api_endpoint,
        "stage": "parse_task"
    }
    return send_request(data)

def choose_model(input, task, metas, api_key, api_type, api_endpoint):
    prompt = replace_slot(choose_model_prompt, {
        "input": input,
        "task": task,
        "metas": metas,
    })
    demos_or_presteps = replace_slot(choose_model_demos_or_presteps, {
        "input": input,
        "task": task,
        "metas": metas
    })
    messages = json.loads(demos_or_presteps)
    messages.insert(0, {"role": "system", "content": choose_model_tprompt})
    messages.append({"role": "user", "content": prompt})
    logger.debug(messages)
    data = {
        "model": LLM,
        "messages": messages,
        "temperature": 0,
        "logit_bias": {item: config["logit_bias"]["choose_model"] for item in choose_model_highlight_ids}, # 5
        "api_key": api_key,
        "api_type": api_type,
        "api_endpoint": api_endpoint,
        "stage": "choose_model"
    }
    return send_request(data)


def response_results(input, results, api_key, api_type, api_endpoint):
    results = [v for k, v in sorted(results.items(), key=lambda item: item[0])]
    prompt = replace_slot(response_results_prompt, {
        "input": input,
    })
    demos_or_presteps = replace_slot(response_results_demos_or_presteps, {
        "input": input,
        "processes": results
    })
    messages = json.loads(demos_or_presteps)
    messages.insert(0, {"role": "system", "content": response_results_tprompt + profile_prompt(input)})
    messages.append({"role": "user", "content": prompt})
    logger.debug(messages)
    data = {
        "model": LLM,
        "messages": messages,
        "temperature": 0,
        "api_key": api_key,
        "api_type": api_type,
        "api_endpoint": api_endpoint,
        "stage": "response_results"
    }
    return send_request(data)

def huggingface_model_inference(model_id, data, task):
    task_url = f"https://api-inference.huggingface.co/models/{model_id}" # InferenceApi does not yet support some tasks
    inference = InferenceApi(repo_id=model_id, token=config["huggingface"]["token"])
    
    # NLP tasks
    if task == "question-answering":
        inputs = {"question": data["text"], "context": (data["context"] if "context" in data else "" )}
        result = inference(inputs)
    if task == "sentence-similarity":
        inputs = {"source_sentence": data["text1"], "target_sentence": data["text2"]}
        result = inference(inputs)
    if task in ["text-classification",  "token-classification", "text2text-generation", "summarization", "translation", "conversational", "text-generation"]:
        inputs = data["text"]
        result = inference(inputs)
    
    # CV tasks
    if task == "visual-question-answering" or task == "document-question-answering":
        img_url = data["image"]
        text = data["text"]
        img_data = image_to_bytes(img_url)
        img_base64 = base64.b64encode(img_data).decode("utf-8")
        json_data = {}
        json_data["inputs"] = {}
        json_data["inputs"]["question"] = text
        json_data["inputs"]["image"] = img_base64
        result = requests.post(task_url, headers=HUGGINGFACE_HEADERS, json=json_data).json()
        # result = inference(inputs) # not support

    if task == "image-to-image":
        img_url = data["image"]
        img_data = image_to_bytes(img_url)
        # result = inference(data=img_data) # not support
        HUGGINGFACE_HEADERS["Content-Length"] = str(len(img_data))
        r = requests.post(task_url, headers=HUGGINGFACE_HEADERS, data=img_data)
        result = r.json()
        if "path" in result:
            result["generated image"] = result.pop("path")
    
    if task == "text-to-image":
        inputs = data["text"]
        img = inference(inputs)
        name = str(uuid.uuid4())[:4]
        img.save(f"public/images/{name}.png")
        result = {}
        result["generated image"] = f"/images/{name}.png"

    if task == "image-segmentation":
        img_url = data["image"]
        img_data = image_to_bytes(img_url)
        image = Image.open(BytesIO(img_data))
        predicted = inference(data=img_data)
        colors = []
        for i in range(len(predicted)):
            colors.append((random.randint(100, 255), random.randint(100, 255), random.randint(100, 255), 155))
        for i, pred in enumerate(predicted):
            label = pred["label"]
            mask = pred.pop("mask").encode("utf-8")
            mask = base64.b64decode(mask)
            mask = Image.open(BytesIO(mask), mode='r')
            mask = mask.convert('L')

            layer = Image.new('RGBA', mask.size, colors[i])
            image.paste(layer, (0, 0), mask)
        name = str(uuid.uuid4())[:4]
        image.save(f"public/images/{name}.jpg")
        result = {}
        result["generated image"] = f"/images/{name}.jpg"
        result["predicted"] = predicted

    if task == "object-detection":
        img_url = data["image"]
        img_data = image_to_bytes(img_url)
        predicted = inference(data=img_data)
        image = Image.open(BytesIO(img_data))
        draw = ImageDraw.Draw(image)
        labels = list(item['label'] for item in predicted)
        color_map = {}
        for label in labels:
            if label not in color_map:
                color_map[label] = (random.randint(0, 255), random.randint(0, 100), random.randint(0, 255))
        for label in predicted:
            box = label["box"]
            draw.rectangle(((box["xmin"], box["ymin"]), (box["xmax"], box["ymax"])), outline=color_map[label["label"]], width=2)
            draw.text((box["xmin"]+5, box["ymin"]-15), label["label"], fill=color_map[label["label"]])
        name = str(uuid.uuid4())[:4]
        image.save(f"public/images/{name}.jpg")
        result = {}
        result["generated image"] = f"/images/{name}.jpg"
        result["predicted"] = predicted

    if task in ["image-classification"]:
        img_url = data["image"]
        img_data = image_to_bytes(img_url)
        result = inference(data=img_data)
 
    if task == "image-to-text":
        img_url = data["image"]
        img_data = image_to_bytes(img_url)
        HUGGINGFACE_HEADERS["Content-Length"] = str(len(img_data))
        r = requests.post(task_url, headers=HUGGINGFACE_HEADERS, data=img_data, proxies=PROXY)
        result = {}
        if "generated_text" in r.json()[0]:
            result["generated text"] = r.json()[0].pop("generated_text")
    
    # AUDIO tasks
    if task == "text-to-speech":
        inputs = data["text"]
        response = inference(inputs, raw_response=True)
        # response = requests.post(task_url, headers=HUGGINGFACE_HEADERS, json={"inputs": text})
        name = str(uuid.uuid4())[:4]
        with open(f"public/audios/{name}.flac", "wb") as f:
            f.write(response.content)
        result = {"generated audio": f"/audios/{name}.flac"}
    if task in ["automatic-speech-recognition", "audio-to-audio", "audio-classification"]:
        audio_url = data["audio"]
        audio_data = requests.get(audio_url, timeout=10).content
        response = inference(data=audio_data, raw_response=True)
        result = response.json()
        if task == "audio-to-audio":
            content = None
            type = None
            for k, v in result[0].items():
                if k == "blob":
                    content = base64.b64decode(v.encode("utf-8"))
                if k == "content-type":
                    type = "audio/flac".split("/")[-1]
            audio = AudioSegment.from_file(BytesIO(content))
            name = str(uuid.uuid4())[:4]
            audio.export(f"public/audios/{name}.{type}", format=type)
            result = {"generated audio": f"/audios/{name}.{type}"}
    return result

ONLINE_SETTINGS = config.get("online") or {}

def image_block(path_or_url):
    """A Claude image content block from a URL or a file under public/."""
    if path_or_url.startswith("http"):
        return {"type": "image", "source": {"type": "url", "url": path_or_url}}
    with open(path_or_url, "rb") as f:
        img_data = f.read()
    media_types = {"JPEG": "image/jpeg", "PNG": "image/png", "GIF": "image/gif", "WEBP": "image/webp"}
    image = Image.open(BytesIO(img_data))
    if image.format not in media_types:
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="PNG")
        img_data, media_type = buffer.getvalue(), "image/png"
    else:
        media_type = media_types[image.format]
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(img_data).decode("utf-8")}}

CLAUDE_TASK_PROMPTS = {
    "image-to-text": "Describe this image in one or two sentences. If it contains any text, also transcribe that text exactly.",
    "visual-question-answering": "Answer this question about the image briefly: {text}",
    "document-question-answering": "Answer this question about the document in the image briefly: {text}",
    "image-classification": "Classify the main subject of this image. Reply with up to three labels, most likely first, one per line as `label: confidence` with confidence between 0 and 1.",
    "question-answering": "Answer the question using only the context.\nContext: {context}\nQuestion: {text}",
    "text-classification": "Classify this text (for example its sentiment or topic). Reply with the label and a confidence between 0 and 1.\nText: {text}",
    "token-classification": "List the named entities in this text, one per line as `entity: type`.\nText: {text}",
    "sentence-similarity": "Rate how similar these two sentences are in meaning, from 0 to 1. Reply with the number only.\n1: {text1}\n2: {text2}",
}

def claude_task_inference(task, data):
    """Run an expert-model task on the leading model, Claude or ChatGPT (vision and text tasks)."""
    use_claude = claude_enabled() and is_backend_available("claude") and (BUDGET is None or BUDGET.allow("primary"))
    if not use_claude and not chatgpt_enabled():
        raise RuntimeError("Claude budget for now is used up" if claude_enabled() else "no online model is enabled (primary_provider)")
    fields = {"text": data.get("text", ""), "context": data.get("context", ""), "text1": data.get("text1", data.get("text", "")), "text2": data.get("text2", "")}
    content = []
    if task in ["image-to-text", "visual-question-answering", "document-question-answering", "image-classification"]:
        content.append(image_block(data["image"]))
    content.append({"type": "text", "text": CLAUDE_TASK_PROMPTS[task].format(**fields) + " " + LANGUAGE_INSTRUCTION.replace("the user ", "")})
    request = {"messages": [{"role": "user", "content": content}]}
    answer = send_anthropic_request(request, API_KEY) if use_claude else send_chatgpt_request(request)
    if isinstance(answer, dict):
        raise RuntimeError(answer["error"]["message"])
    if task == "image-classification":
        return {"predicted": answer}
    return {"generated text": answer}

def local_task_inference(task, data):
    """Run an expert-model task on the local LLM (text tasks) or local vision model (image tasks), no subscription needed."""
    local_config = config.get("local") or {}
    vision = task in ["image-to-text", "visual-question-answering", "document-question-answering", "image-classification"]
    model = local_config.get("vision_model") if vision else local_config.get("model")
    if not model:
        raise RuntimeError("no local vision model is set (local.vision_model)" if vision else "no local model is set")
    fields = {"text": data.get("text", ""), "context": data.get("context", ""), "text1": data.get("text1", data.get("text", "")), "text2": data.get("text2", "")}
    content = []
    if vision:
        block = image_block(data["image"])
        if block["source"]["type"] == "url":  # the local server may not fetch URLs: send the bytes
            fetched = requests.get(block["source"]["url"], timeout=30)
            media_type = fetched.headers.get("content-type", "image/jpeg").split(";")[0]
            url = f"data:{media_type};base64,{base64.b64encode(fetched.content).decode('utf-8')}"
        else:
            url = f"data:{block['source']['media_type']};base64,{block['source']['data']}"
        content.append({"type": "image_url", "image_url": {"url": url}})
    content.append({"type": "text", "text": CLAUDE_TASK_PROMPTS[task].format(**fields) + " " + LANGUAGE_INSTRUCTION.replace("the user ", "")})
    request = {"messages": [{"role": "user", "content": content}]}
    if vision:
        request["model"] = model
    answer = send_local_request(request) if not vision else send_local_vision_request(request)
    if isinstance(answer, dict):
        raise RuntimeError(answer["error"]["message"])
    if task == "image-classification":
        return {"predicted": answer}
    return {"generated text": answer}

def send_local_vision_request(request):
    local_config = config["local"]
    endpoint = f"{local_config['endpoint'].rstrip('/')}/v1/chat/completions"
    try:
        body = requests.post(endpoint, json=request, proxies=PROXY, timeout=local_config.get("timeout", 300)).json()
    except (requests.RequestException, ValueError) as e:
        return {"error": {"message": f"Cannot reach the local vision model: {e}"}}
    if "error" in body:
        return {"error": {"message": str(body["error"])}}
    return re.sub(r"<think>.*?</think>", "", body["choices"][0]["message"]["content"], flags=re.DOTALL).strip()

def online_model_inference(task, data):
    """Run a task online when no local model can. See online_inference.py."""
    if not ONLINE_SETTINGS.get("enabled"):
        return None
    errors = []
    for service in online_inference.task_services(task, ONLINE_SETTINGS):
        try:
            if service == "claude" and task in CLAUDE_TASK_PROMPTS and PRIMARY_PROVIDER != "local":
                result = claude_task_inference(task, data)
            elif service == "local" and task in CLAUDE_TASK_PROMPTS:
                result = local_task_inference(task, data)
            elif service == "edge_tts" and task == "text-to-speech":
                result = online_inference.edge_tts_speech(data["text"], ONLINE_SETTINGS.get("edge_tts") or {}, LANGUAGE)
            elif service == "huggingface" and ONLINE_SETTINGS.get("allow_paid"):
                token = config["huggingface"].get("token") or os.getenv("HUGGINGFACE_ACCESS_TOKEN")
                result = online_inference.huggingface_inference(task, data, ONLINE_SETTINGS, token, logger)
            else:
                continue
            logger.info(f"task {task} ran online on {service}")
            return {"service": service, "result": result}
        except Exception as e:
            logger.warning(f"online {service} failed for {task}: {e}")
            errors.append(f"{service}: {e}")
    if errors:
        return {"service": None, "result": {"error": "online services failed: " + "; ".join(errors)}}
    return None

def run_online(input, command, results, id, reason):
    """Try the task online; record and return True/False, or None if no online service fits."""
    online = online_model_inference(command["task"], command["args"])
    if online is None:
        return None
    choose = {"id": f"online:{online['service']}", "reason": reason}
    results[id] = collect_result(command, choose, online["result"])
    if "error" in online["result"]:
        record_case(success=False, **{"input": input, "task": command, "reason": online["result"]["error"], "op": "message"})
        return False
    return True

def free_vram_for_expert_models():
    """On a GPU with little VRAM (e.g. 8 GB), the local LLM and an expert model such as
    Stable Diffusion do not fit at the same time. Ask Ollama to unload the LLM before an
    expert model runs; Ollama loads it again on the next LLM request."""
    local_config = config.get("local") or {}
    if not local_config.get("free_vram_for_experts") or API_TYPE not in ["auto", "local"]:
        return
    try:
        requests.post(f"{local_config['endpoint'].rstrip('/')}/api/generate",
                      json={"model": local_config.get("model") or LLM, "keep_alive": 0}, timeout=10)
    except requests.RequestException as e:
        logger.debug(f"could not unload the local LLM: {e}")

def local_model_inference(model_id, data, task):
    if MODES is not None and MODES.blocks_gpu():
        # Game mode: the GPU belongs to the game; run_task then tries the task online.
        return {"error": "Game mode is on, so the local expert models do not use the GPU now."}
    task_url = f"{Model_Server}/models/{model_id}"
    free_vram_for_expert_models()
    
    # contronlet
    if model_id.startswith("lllyasviel/sd-controlnet-"):
        img_url = data["image"]
        text = data["text"]
        response = requests.post(task_url, json={"img_url": img_url, "text": text})
        results = response.json()
        if "path" in results:
            results["generated image"] = results.pop("path")
        return results
    if model_id.endswith("-control"):
        img_url = data["image"]
        response = requests.post(task_url, json={"img_url": img_url})
        results = response.json()
        if "path" in results:
            results["generated image"] = results.pop("path")
        return results
        
    if task == "text-to-video":
        response = requests.post(task_url, json=data)
        results = response.json()
        if "path" in results:
            results["generated video"] = results.pop("path")
        return results

    # NLP tasks
    if task == "question-answering" or task == "sentence-similarity":
        response = requests.post(task_url, json=data)
        return response.json()
    if task in ["text-classification",  "token-classification", "text2text-generation", "summarization", "translation", "conversational", "text-generation"]:
        response = requests.post(task_url, json=data)
        return response.json()

    # CV tasks
    if task == "depth-estimation":
        img_url = data["image"]
        response = requests.post(task_url, json={"img_url": img_url})
        results = response.json()
        if "path" in results:
            results["generated image"] = results.pop("path")
        return results
    if task == "image-segmentation":
        img_url = data["image"]
        response = requests.post(task_url, json={"img_url": img_url})
        results = response.json()
        results["generated image"] = results.pop("path")
        return results
    if task == "image-to-image":
        img_url = data["image"]
        response = requests.post(task_url, json={"img_url": img_url})
        results = response.json()
        if "path" in results:
            results["generated image"] = results.pop("path")
        return results
    if task == "text-to-image":
        response = requests.post(task_url, json=data)
        results = response.json()
        if "path" in results:
            results["generated image"] = results.pop("path")
        return results
    if task == "object-detection":
        img_url = data["image"]
        response = requests.post(task_url, json={"img_url": img_url})
        predicted = response.json()
        if "error" in predicted:
            return predicted
        image = load_image(img_url)
        draw = ImageDraw.Draw(image)
        labels = list(item['label'] for item in predicted)
        color_map = {}
        for label in labels:
            if label not in color_map:
                color_map[label] = (random.randint(0, 255), random.randint(0, 100), random.randint(0, 255))
        for label in predicted:
            box = label["box"]
            draw.rectangle(((box["xmin"], box["ymin"]), (box["xmax"], box["ymax"])), outline=color_map[label["label"]], width=2)
            draw.text((box["xmin"]+5, box["ymin"]-15), label["label"], fill=color_map[label["label"]])
        name = str(uuid.uuid4())[:4]
        image.save(f"public/images/{name}.jpg")
        results = {}
        results["generated image"] = f"/images/{name}.jpg"
        results["predicted"] = predicted
        return results
    if task in ["image-classification", "image-to-text", "document-question-answering", "visual-question-answering"]:
        img_url = data["image"]
        text = None
        if "text" in data:
            text = data["text"]
        response = requests.post(task_url, json={"img_url": img_url, "text": text})
        results = response.json()
        return results
    # AUDIO tasks
    if task == "text-to-speech":
        response = requests.post(task_url, json=data)
        results = response.json()
        if "path" in results:
            results["generated audio"] = results.pop("path")
        return results
    if task in ["automatic-speech-recognition", "audio-to-audio", "audio-classification"]:
        audio_url = data["audio"]
        response = requests.post(task_url, json={"audio_url": audio_url})
        return response.json()


def model_inference(model_id, data, hosted_on, task):
    if hosted_on == "unknown":
        localStatusUrl = f"{Model_Server}/status/{model_id}"
        r = requests.get(localStatusUrl)
        logger.debug("Local Server Status: " + str(r.json()))
        if r.status_code == 200 and "loaded" in r.json() and r.json()["loaded"]:
            hosted_on = "local"
        elif inference_mode != "local":
            huggingfaceStatusUrl = f"https://api-inference.huggingface.co/status/{model_id}"
            r = requests.get(huggingfaceStatusUrl, headers=HUGGINGFACE_HEADERS, proxies=PROXY)
            logger.debug("Huggingface Status: " + str(r.json()))
            if r.status_code == 200 and "loaded" in r.json() and r.json()["loaded"]:
                hosted_on = "huggingface"
    try:
        if hosted_on == "local":
            inference_result = local_model_inference(model_id, data, task)
        elif hosted_on == "huggingface":
            inference_result = huggingface_model_inference(model_id, data, task)
    except Exception as e:
        print(e)
        traceback.print_exc()
        inference_result = {"error":{"message": str(e)}}
    return inference_result


def get_model_status(model_id, url, headers, queue = None):
    endpoint_type = "huggingface" if "huggingface" in url else "local"
    try:
        if "huggingface" in url:
            r = requests.get(url, headers=headers, proxies=PROXY, timeout=10)
        else:
            r = requests.get(url, timeout=10)
        loaded = r.status_code == 200 and "loaded" in r.json() and r.json()["loaded"]
    except (requests.RequestException, ValueError):
        loaded = False  # unreachable endpoint; without this the caller waits forever
    if loaded:
        if queue:
            queue.put((model_id, True, endpoint_type))
        return True
    else:
        if queue:
            queue.put((model_id, False, None))
        return False

def get_avaliable_models(candidates, topk=5):
    all_available_models = {"local": [], "huggingface": []}
    threads = []
    result_queue = Queue()

    for candidate in candidates:
        model_id = candidate["id"]

        if inference_mode != "local":
            huggingfaceStatusUrl = f"https://api-inference.huggingface.co/status/{model_id}"
            thread = threading.Thread(target=get_model_status, args=(model_id, huggingfaceStatusUrl, HUGGINGFACE_HEADERS, result_queue))
            threads.append(thread)
            thread.start()
        
        if inference_mode != "huggingface" and config["local_deployment"] != "minimal":
            localStatusUrl = f"{Model_Server}/status/{model_id}"
            thread = threading.Thread(target=get_model_status, args=(model_id, localStatusUrl, {}, result_queue))
            threads.append(thread)
            thread.start()
        
    result_count = len(threads)
    while result_count:
        model_id, status, endpoint_type = result_queue.get()
        if status and model_id not in all_available_models:
            all_available_models[endpoint_type].append(model_id)
        if len(all_available_models["local"] + all_available_models["huggingface"]) >= topk:
            break
        result_count -= 1

    for thread in threads:
        thread.join()

    return all_available_models

def collect_result(command, choose, inference_result):
    result = {"task": command}
    result["inference result"] = inference_result
    result["choose model result"] = choose
    logger.debug(f"inference result: {inference_result}")
    return result


def app_llm(api_key, api_type, api_endpoint):
    """The LLM function the app connectors use: (system, user) -> text. Routed like every
    other stage (`app_command`), so a local answer is checked by Claude."""
    def ask(system, user):
        data = {
            "model": LLM,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "api_key": api_key,
            "api_type": api_type,
            "api_endpoint": api_endpoint,
            "stage": "app_command",
        }
        answer = send_request(data)
        if isinstance(answer, dict):
            message = answer["error"]["message"] if isinstance(answer.get("error"), dict) else str(answer)
            raise app_connectors.AppError(app_connectors.tr(f"Jazykový model neodpověděl: {message}", f"The language model did not answer: {message}"))
        return answer
    return ask

def pc_llm(api_key, api_type, api_endpoint):
    """LLM for PC control (stage `pc_command`). After each call `ask.verified` says whether Claude
    wrote or checked the steps; if not, PC control asks Tomáš before changing anything."""
    def ask(system, user):
        data = {"model": LLM, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": 0, "api_key": api_key, "api_type": api_type, "api_endpoint": api_endpoint, "stage": "pc_command"}
        ROUTE_INFO.verified = False
        answer = send_request(data)
        if isinstance(answer, dict):
            message = answer["error"]["message"] if isinstance(answer.get("error"), dict) else str(answer)
            raise app_connectors.AppError(app_connectors.tr(f"Jazykový model neodpověděl: {message}", f"The language model did not answer: {message}"))
        ask.verified = bool(getattr(ROUTE_INFO, "verified", False)) if api_type == "auto" else api_type == "anthropic"
        return answer
    ask.verified = False
    return ask

def pc_vision(api_key):
    """Claude with a screenshot: (system, text, image path) -> text. Only Claude looks at the screen."""
    def look(system, text, image_path):
        if not is_backend_available("claude"):
            raise app_connectors.AppError(app_connectors.tr("Claude teď není k dispozici, obrazovku bez něj neovládám.",
                                                            "Claude is not available now; I don't operate the screen without it."))
        if BUDGET is not None and not BUDGET.allow("primary"):
            raise app_connectors.AppError(app_connectors.tr("Claude má pro teď vyčerpaný týdenní rozpočet, obrazovku teď neovládám.",
                                                            "Claude's budget for now is used up; I don't operate the screen now."))
        with open(image_path, "rb") as f:
            image = base64.b64encode(f.read()).decode()
        data = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}},
            {"type": "text", "text": text}]}]}
        answer = send_anthropic_request(data, api_key)
        if isinstance(answer, dict):
            retry_at = answer.pop("retry_at", None)
            if answer.pop("unavailable", False):
                mark_backend_down("claude", answer["error"]["message"], retry_at)
            raise app_connectors.AppError(app_connectors.tr("Claude neodpověděl: ", "Claude did not answer: ") + answer["error"]["message"])
        return answer
    return look

def run_pc_task(command, results, api_key, api_type, api_endpoint):
    text = command["args"].get("text", "")
    result = PC.run(text, pc_llm(api_key, api_type, api_endpoint), pc_vision(api_key))
    results[command["id"]] = collect_result(command, {"id": "pc-control", "reason": "Control of this PC."}, result)
    return "error" not in result

def run_app_task(command, results, api_key, api_type, api_endpoint):
    task = command["task"]
    text = command["args"].get("text", "")
    result = APPS.run(task, text, app_llm(api_key, api_type, api_endpoint))
    results[command["id"]] = collect_result(command, {"id": f"app:{task}", "reason": "Connected app on this PC."}, result)
    return "error" not in result

def app_answer(results):
    """The answer when every task was an app task: what the apps said, without another LLM call."""
    lines = []
    for _, r in sorted(results.items()):
        out = r["inference result"]
        lines.append(out.get("generated text") or (app_connectors.tr("Nepodařilo se: ", "Failed: ") + out["error"] if "error" in out else json.dumps(out, ensure_ascii=False)))
    return "\n\n".join(lines)

def run_task(input, command, results, api_key, api_type, api_endpoint):
    id = command["id"]
    args = command["args"]
    task = command["task"]
    deps = command["dep"]
    if deps[0] != -1:
        dep_tasks = [results[dep] for dep in deps]
    else:
        dep_tasks = []
    
    logger.debug(f"Run task: {id} - {task}")
    logger.debug("Deps: " + json.dumps(dep_tasks))

    if deps[0] != -1:
        if "image" in args and "<GENERATED>-" in args["image"]:
            resource_id = int(args["image"].split("-")[1])
            if "generated image" in results[resource_id]["inference result"]:
                args["image"] = results[resource_id]["inference result"]["generated image"]
        if "audio" in args and "<GENERATED>-" in args["audio"]:
            resource_id = int(args["audio"].split("-")[1])
            if "generated audio" in results[resource_id]["inference result"]:
                args["audio"] = results[resource_id]["inference result"]["generated audio"]
        if "text" in args and "<GENERATED>-" in args["text"]:
            resource_id = int(args["text"].split("-")[1])
            if "generated text" in results[resource_id]["inference result"]:
                args["text"] = results[resource_id]["inference result"]["generated text"]

    text = image = audio = None
    for dep_task in dep_tasks:
        if "generated text" in dep_task["inference result"]:
            text = dep_task["inference result"]["generated text"]
            logger.debug("Detect the generated text of dependency task (from results):" + text)
        elif "text" in dep_task["task"]["args"]:
            text = dep_task["task"]["args"]["text"]
            logger.debug("Detect the text of dependency task (from args): " + text)
        if "generated image" in dep_task["inference result"]:
            image = dep_task["inference result"]["generated image"]
            logger.debug("Detect the generated image of dependency task (from results): " + image)
        elif "image" in dep_task["task"]["args"]:
            image = dep_task["task"]["args"]["image"]
            logger.debug("Detect the image of dependency task (from args): " + image)
        if "generated audio" in dep_task["inference result"]:
            audio = dep_task["inference result"]["generated audio"]
            logger.debug("Detect the generated audio of dependency task (from results): " + audio)
        elif "audio" in dep_task["task"]["args"]:
            audio = dep_task["task"]["args"]["audio"]
            logger.debug("Detect the audio of dependency task (from args): " + audio)

    if "image" in args and "<GENERATED>" in args["image"]:
        if image:
            args["image"] = image
    if "audio" in args and "<GENERATED>" in args["audio"]:
        if audio:
            args["audio"] = audio
    if "text" in args and "<GENERATED>" in args["text"]:
        if text:
            args["text"] = text

    for resource in ["image", "audio"]:
        if resource in args and not args[resource].startswith("public/") and len(args[resource]) > 0 and not args[resource].startswith("http"):
            args[resource] = f"public/{args[resource]}"
    
    if "-text-to-image" in command['task'] and "text" not in args:
        logger.debug("control-text-to-image task, but text is empty, so we use control-generation instead.")
        control = task.split("-")[0]
        
        if control == "seg":
            task = "image-segmentation"
            command['task'] = task
        elif control == "depth":
            task = "depth-estimation"
            command['task'] = task
        else:
            task = f"{control}-control"

    command["args"] = args
    logger.debug(f"parsed task: {command}")

    if APPS is not None and task in APPS.tasks:
        return run_app_task(command, results, api_key, api_type, api_endpoint)
    if MODES is not None and task == jarvis_modes.TASK:
        result = MODES.run(args.get("text", ""), app_llm(api_key, api_type, api_endpoint))
        results[id] = collect_result(command, {"id": "jarvis-mode", "reason": "JARVIS modes."}, result)
        return "error" not in result
    if PC is not None and task == pc_control.TASK:
        return run_pc_task(command, results, api_key, api_type, api_endpoint)

    if task.endswith("-text-to-image") or task.endswith("-control"):
        if inference_mode != "huggingface":
            if task.endswith("-text-to-image"):
                control = task.split("-")[0]
                best_model_id = f"lllyasviel/sd-controlnet-{control}"
            else:
                best_model_id = task
            hosted_on = "local"
            reason = "ControlNet is the best model for this task."
            choose = {"id": best_model_id, "reason": reason}
            logger.debug(f"chosen model: {choose}")
        else:
            logger.warning(f"Task {command['task']} is not available. ControlNet need to be deployed locally.")
            record_case(success=False, **{"input": input, "task": command, "reason": f"Task {command['task']} is not available. ControlNet need to be deployed locally.", "op":"message"})
            inference_result = {"error": f"service related to ControlNet is not available."}
            results[id] = collect_result(command, "", inference_result)
            return False
    elif task in ["summarization", "translation", "conversational", "text-generation", "text2text-generation"]: # ChatGPT Can do
        best_model_id = "ChatGPT"
        reason = "ChatGPT performs well on some NLP tasks as well."
        choose = {"id": best_model_id, "reason": reason}
        messages = [{
            "role": "user",
            "content": f"[ {input} ] contains a task in JSON format {command}. Now you are a {command['task']} system, the arguments are {command['args']}. Just help me do {command['task']} and give me the result. The result must be in text form without any urls."
        }]
        response = chitchat(messages, api_key, api_type, api_endpoint)
        results[id] = collect_result(command, choose, {"response": response})
        return True
    else:
        if task not in MODELS_MAP:
            online_done = run_online(input, command, results, id, "No local model for this task, so it ran online.")
            if online_done is not None:
                return online_done
            logger.warning(f"no available models on {task} task.")
            record_case(success=False, **{"input": input, "task": command, "reason": f"task not support: {command['task']}", "op":"message"})
            inference_result = {"error": f"{command['task']} not found in available tasks."}
            results[id] = collect_result(command, "", inference_result)
            return False

        candidates = MODELS_MAP[task][:10]
        all_avaliable_models = get_avaliable_models(candidates, config["num_candidate_models"])
        all_avaliable_model_ids = all_avaliable_models["local"] + all_avaliable_models["huggingface"]
        logger.debug(f"avaliable models on {command['task']}: {all_avaliable_models}")

        if len(all_avaliable_model_ids) == 0:
            online_done = run_online(input, command, results, id, "No local model is loaded for this task, so it ran online.")
            if online_done is not None:
                return online_done
            logger.warning(f"no available models on {command['task']}")
            record_case(success=False, **{"input": input, "task": command, "reason": f"no available models: {command['task']}", "op":"message"})
            inference_result = {"error": f"no available models on {command['task']} task."}
            results[id] = collect_result(command, "", inference_result)
            return False
            
        if len(all_avaliable_model_ids) == 1:
            best_model_id = all_avaliable_model_ids[0]
            hosted_on = "local" if best_model_id in all_avaliable_models["local"] else "huggingface"
            reason = "Only one model available."
            choose = {"id": best_model_id, "reason": reason}
            logger.debug(f"chosen model: {choose}")
        else:
            cand_models_info = [
                {
                    "id": model["id"],
                    "inference endpoint": all_avaliable_models.get(
                        "local" if model["id"] in all_avaliable_models["local"] else "huggingface"
                    ),
                    "likes": model.get("likes"),
                    "description": model.get("description", "")[:config["max_description_length"]],
                    # "language": model.get("meta").get("language") if model.get("meta") else None,
                    "tags": model.get("meta").get("tags") if model.get("meta") else None,
                }
                for model in candidates
                if model["id"] in all_avaliable_model_ids
            ]

            choose_str = choose_model(input, command, cand_models_info, api_key, api_type, api_endpoint)
            logger.debug(f"chosen model: {choose_str}")
            try:
                choose = json.loads(choose_str)
                reason = choose["reason"]
                best_model_id = choose["id"]
                hosted_on = "local" if best_model_id in all_avaliable_models["local"] else "huggingface"
            except Exception as e:
                logger.warning(f"the response [ {choose_str} ] is not a valid JSON, try to find the model id and reason in the response.")
                choose_str = find_json(choose_str)
                best_model_id, reason, choose  = get_id_reason(choose_str)
                hosted_on = "local" if best_model_id in all_avaliable_models["local"] else "huggingface"
    inference_result = model_inference(best_model_id, args, hosted_on, command['task'])

    if "error" in inference_result:
        online_done = run_online(input, command, results, id, f"The local model {best_model_id} failed, so the task ran online.")
        if online_done is not None:
            return online_done
        logger.warning(f"Inference error: {inference_result['error']}")
        record_case(success=False, **{"input": input, "task": command, "reason": f"inference error: {inference_result['error']}", "op":"message"})
        results[id] = collect_result(command, choose, inference_result)
        return False
    
    results[id] = collect_result(command, choose, inference_result)
    return True

# The owner can send one request to the local model only by starting it with "lokálně:"
# (or "lokalne:", "local:"), e.g. "lokálně: shrň tenhle soubor".
LOCAL_PREFIX = re.compile(r"^\s*(lokálně|lokalne|local)\s*:\s*", re.IGNORECASE)

def force_local(messages, api_type, api_endpoint):
    content = messages[-1].get("content")
    if not isinstance(content, str) or not LOCAL_PREFIX.match(content) or not (config.get("local") or {}).get("endpoint"):
        return messages, api_type, api_endpoint
    messages = messages[:-1] + [dict(messages[-1], content=LOCAL_PREFIX.sub("", content, count=1))]
    logger.info("the owner asked for the local model for this request")
    return messages, "local", f"{config['local']['endpoint'].rstrip('/')}/v1/chat/completions"

def learn_from_conversation(question, answer, previous="", problems=()):
    """The local model picks out preferences and habits in the background (no subscription usage)."""
    def ask_local(prompt):
        if not config.get("local") or not is_backend_available("local"):
            return None  # the conversation is still remembered; only the extraction is skipped
        reply = send_local_request({"messages": [{"role": "user", "content": prompt}], "temperature": 0})
        return reply if isinstance(reply, str) else None
    PROFILE.learn(question, answer, ask_local, previous=previous, problems=problems)

def chat_huggingface(messages, api_key, api_type, api_endpoint, return_planning = False, return_results = False):
    try:
        result = _chat_huggingface(messages, api_key, api_type, api_endpoint, return_planning, return_results)
    except Exception as e:  # a crash is a mistake to learn from too
        REQUEST_PROBLEMS.setdefault(messages[-1].get("content"), []).append(f"crash: {e}")
        result = {"message": f"Error: {e}"}
        logger.exception("chat failed")
    content = messages[-1].get("content")
    problems = REQUEST_PROBLEMS.pop(content, []) if isinstance(content, str) else []
    if not return_planning and not return_results and isinstance(result, dict) and isinstance(content, str):
        previous = next((m.get("content") for m in reversed(messages[:-1]) if m.get("role") == "assistant"), "")
        learn_from_conversation(LOCAL_PREFIX.sub("", content, count=1), result.get("message", ""), previous, problems)
    return result

def _chat_huggingface(messages, api_key, api_type, api_endpoint, return_planning = False, return_results = False):
    messages, api_type, api_endpoint = force_local(messages, api_type, api_endpoint)
    start = time.time()
    context = messages[:-1]
    input = messages[-1]["content"]
    logger.info("*"*80)
    logger.info(f"input: {input}")

    if PC is not None and isinstance(input, str):
        # "ano 1234" (confirm), "ne", "vrať to" (undo), "stop", "co jsi dělal" without planning
        quick = PC.quick(input, pc_vision(api_key))
        if quick is not None:
            record_case(success=True, **{"input": input, "task": "pc-control (quick)", "response": quick["generated text"], "op": "pc"})
            return {"message": quick["generated text"]}

    if MODES is not None and isinstance(input, str):
        quick = MODES.quick(input)  # "herní režim", "jsem ve škole do 14:30", "tohle je hra" without any LLM call
        if quick is not None:
            message = quick.get("generated text") or app_connectors.tr("Nepodařilo se: ", "Failed: ") + str(quick.get("error"))
            record_case(success="error" not in quick, **{"input": input, "task": "jarvis-mode (quick)", "response": message, "op": "mode"})
            return {"message": message}

    if COMMS is not None and isinstance(input, str):
        quick = COMMS.quick(input)  # "zavolej mi v 6:45", "připomeň mi za 20 minut ...", "ranní přehled"
        if quick is not None:
            message = quick.get("generated text") or str(quick.get("error"))
            record_case(success="error" not in quick, **{"input": input, "task": "jarvis-comms (quick)", "response": message, "op": "comms"})
            return {"message": message}

    if APPS is not None and isinstance(input, str):
        confirmed = APPS.answer_pending(input)  # "ano"/"ne" to a question such as deleting an event
        if confirmed is not None:
            message = confirmed.get("generated text") or app_connectors.tr("Nepodařilo se: ", "Failed: ") + str(confirmed.get("error"))
            record_case(success="error" not in confirmed, **{"input": input, "task": "confirmation", "response": message, "op": "app"})
            return {"message": message}
        quick = APPS.quick(input)  # "další", "pauza", ... without any LLM call
        if quick is not None:
            message = quick.get("generated text") or app_connectors.tr("Nepodařilo se: ", "Failed: ") + str(quick.get("error"))
            record_case(success="error" not in quick, **{"input": input, "task": "music-control (quick)", "response": message, "op": "app"})
            return {"message": message}

    task_str = parse_task(context, input, api_key, api_type, api_endpoint)

    if "error" in task_str:
        record_case(success=False, **{"input": input, "task": task_str, "reason": f"task parsing error: {task_str['error']['message']}", "op":"report message"})
        return {"message": task_str["error"]["message"]}

    task_str = task_str.strip()
    # Chat models such as Claude may wrap the JSON in a ```json code fence.
    fence = re.match(r"^```[a-zA-Z]*\s*(.*?)\s*```$", task_str, re.DOTALL)
    if fence:
        task_str = fence.group(1).strip()
    logger.info(task_str)

    try:
        tasks = json.loads(task_str)
    except Exception as e:
        logger.debug(e)
        response = chitchat(messages, api_key, api_type, api_endpoint)
        record_case(success=False, **{"input": input, "task": task_str, "reason": "task parsing fail", "op":"chitchat"})
        return {"message": response}
    
    if task_str == "[]":  # using LLM response for empty task
        record_case(success=False, **{"input": input, "task": [], "reason": "task parsing fail: empty", "op": "chitchat"})
        response = chitchat(messages, api_key, api_type, api_endpoint)
        return {"message": response}

    if len(tasks) == 1 and tasks[0]["task"] in ["summarization", "translation", "conversational", "text-generation", "text2text-generation"]:
        record_case(success=True, **{"input": input, "task": tasks, "reason": "chitchat tasks", "op": "chitchat"})
        response = chitchat(messages, api_key, api_type, api_endpoint)
        return {"message": response}

    tasks = unfold(tasks)
    tasks = fix_dep(tasks)
    logger.debug(tasks)
    
    if return_planning:
        return tasks

    results = {}
    threads = []
    tasks = tasks[:]
    d = dict()
    retry = 0
    while True:
        num_thread = len(threads)
        for task in tasks:
            # logger.debug(f"d.keys(): {d.keys()}, dep: {dep}")
            for dep_id in task["dep"]:
                if dep_id >= task["id"]:
                    task["dep"] = [-1]
                    break
            dep = task["dep"]
            if dep[0] == -1 or len(list(set(dep).intersection(d.keys()))) == len(dep):
                tasks.remove(task)
                thread = threading.Thread(target=run_task, args=(input, task, d, api_key, api_type, api_endpoint))
                thread.start()
                threads.append(thread)
        if num_thread == len(threads):
            time.sleep(0.5)
            retry += 1
        if retry > 160:
            logger.debug("User has waited too long, Loop break.")
            break
        if len(tasks) == 0:
            break
    for thread in threads:
        thread.join()
    
    results = d.copy()

    logger.debug(results)
    if return_results:
        return results

    direct_tasks = set(APPS.tasks if APPS is not None else []) | ({pc_control.TASK} if PC is not None else set()) | (
        {jarvis_modes.TASK} if MODES is not None else set())
    # PC results are always passed on word for word when they hold a confirmation code.
    pc_waits = PC is not None and any(r["task"]["task"] == pc_control.TASK and r["inference result"].get("waiting")
                                      for r in results.values())
    if results and (pc_waits or ((config.get("apps") or {}).get("direct_answers", True) and all(
            r["task"]["task"] in direct_tasks for r in results.values()))):
        response = app_answer(results)
        record_case(success=True, **{"input": input, "task": task_str, "results": results, "response": response, "during": time.time() - start, "op": "app"})
        return {"message": response}

    response = response_results(input, results, api_key, api_type, api_endpoint).strip()

    end = time.time()
    during = end - start

    answer = {"message": response}
    record_case(success=True, **{"input": input, "task": task_str, "results": results, "response": response, "during": during, "op":"response"})
    logger.info(f"response: {response}")
    return answer

def test():
    # single round examples
    inputs = [
        "Given a collection of image A: /examples/a.jpg, B: /examples/b.jpg, C: /examples/c.jpg, please tell me how many zebras in these picture?"
        "Can you give me a picture of a small bird flying in the sky with trees and clouds. Generate a high definition image if possible.",
        "Please answer all the named entities in the sentence: Iron Man is a superhero appearing in American comic books published by Marvel Comics. The character was co-created by writer and editor Stan Lee, developed by scripter Larry Lieber, and designed by artists Don Heck and Jack Kirby.",
        "please dub for me: 'Iron Man is a superhero appearing in American comic books published by Marvel Comics. The character was co-created by writer and editor Stan Lee, developed by scripter Larry Lieber, and designed by artists Don Heck and Jack Kirby.'"
        "Given an image: https://huggingface.co/datasets/mishig/sample_images/resolve/main/palace.jpg, please answer the question: What is on top of the building?",
        "Please generate a canny image based on /examples/f.jpg"
        ]
        
    for input in inputs:
        messages = [{"role": "user", "content": input}]
        chat_huggingface(messages, API_KEY, API_TYPE, API_ENDPOINT, return_planning = False, return_results = False)
    
    # multi rounds example
    messages = [
        {"role": "user", "content": "Please generate a canny image based on /examples/f.jpg"},
        {"role": "assistant", "content": """Sure. I understand your request. Based on the inference results of the models, I have generated a canny image for you. The workflow I used is as follows: First, I used the image-to-text model (nlpconnect/vit-gpt2-image-captioning) to convert the image /examples/f.jpg to text. The generated text is "a herd of giraffes and zebras grazing in a field". Second, I used the canny-control model (canny-control) to generate a canny image from the text. Unfortunately, the model failed to generate the canny image. Finally, I used the canny-text-to-image model (lllyasviel/sd-controlnet-canny) to generate a canny image from the text. The generated image is located at /images/f16d.png. I hope this answers your request. Is there anything else I can help you with?"""},
        {"role": "user", "content": """then based on the above canny image and a prompt "a photo of a zoo", generate a new image."""},
    ]
    chat_huggingface(messages, API_KEY, API_TYPE, API_ENDPOINT, return_planning = False, return_results = False)

def cli():
    messages = []
    print(f"Welcome to {ASSISTANT_NAME}! A collaborative system that consists of an LLM as the controller and numerous expert models as collaborative executors. {ASSISTANT_NAME} can plan tasks, schedule Hugging Face models, generate friendly responses based on your requests, and help you with many things. Please enter your request (`exit` to exit).")
    while True:
        message = input("[ User ]: ")
        if message == "exit":
            break
        messages.append({"role": "user", "content": message})
        answer = chat_huggingface(messages, API_KEY, API_TYPE, API_ENDPOINT, return_planning=False, return_results=False)
        print(f"[ {ASSISTANT_NAME} ]: ", answer["message"])
        messages.append({"role": "assistant", "content": answer["message"]})


def server():
    http_listen = config["http_listen"]
    host = http_listen["host"]
    port = http_listen["port"]

    app = flask.Flask(__name__, static_folder="public", static_url_path="/")
    app.config['DEBUG'] = False
    CORS(app)
    
    @cross_origin()
    @app.route('/tasks', methods=['POST'])
    def tasks():
        data = request.get_json()
        messages = data["messages"]
        api_key = data.get("api_key", API_KEY)
        api_endpoint = data.get("api_endpoint", API_ENDPOINT)
        api_type = data.get("api_type", API_TYPE)
        if api_key is None or api_type is None or api_endpoint is None:
            return jsonify({"error": "Please provide api_key, api_type and api_endpoint"}) 
        response = chat_huggingface(messages, api_key, api_type, api_endpoint, return_planning=True)
        return jsonify(response)

    @cross_origin()
    @app.route('/results', methods=['POST'])
    def results():
        data = request.get_json()
        messages = data["messages"]
        api_key = data.get("api_key", API_KEY)
        api_endpoint = data.get("api_endpoint", API_ENDPOINT)
        api_type = data.get("api_type", API_TYPE)
        if api_key is None or api_type is None or api_endpoint is None:
            return jsonify({"error": "Please provide api_key, api_type and api_endpoint"}) 
        response = chat_huggingface(messages, api_key, api_type, api_endpoint, return_results=True)
        return jsonify(response)

    @cross_origin()
    @app.route('/hugginggpt', methods=['POST'])
    def chat():
        data = request.get_json()
        messages = data["messages"]
        api_key = data.get("api_key", API_KEY)
        api_endpoint = data.get("api_endpoint", API_ENDPOINT)
        api_type = data.get("api_type", API_TYPE)
        if api_key is None or api_type is None or api_endpoint is None:
            return jsonify({"error": "Please provide api_key, api_type and api_endpoint"}) 
        response = chat_huggingface(messages, api_key, api_type, api_endpoint)
        return jsonify(response)

    @app.route('/notify', methods=['POST'])
    def notify():
        """For other parts of JARVIS on this PC (e.g. the iPhone connector or a script):
        {"category": "calendar", "title": "...", "text": "...", "priority": "default"}"""
        data = request.get_json(silent=True) or {}
        if MODES is None:
            return jsonify({"error": "modes are off (modes.enabled in the config)"}), 400
        if not str(data.get("title") or data.get("text") or "").strip():
            return jsonify({"error": "title or text is required"}), 400
        sent = MODES.notify(str(data.get("category") or "jarvis"), str(data.get("title") or "JARVIS"),
                            str(data.get("text") or ""), str(data.get("priority") or "default"))
        return jsonify({"sent": sent, "mode": MODES.current})

    @app.route('/comms/status', methods=['GET'])
    def comms_status():
        """For Jarvis Hub ("Zprávy a volání"): Telegram, ntfy, the call page, Twilio (no secrets)."""
        if COMMS is None:
            return jsonify({"error": "comms are off (comms.enabled in the config)"}), 400
        return jsonify(COMMS.status())

    @app.route('/comms/test-call', methods=['POST'])
    def comms_test_call():
        """{"kind": "phone"} = one real Twilio call (paid; the owner pressed the button), {"kind": "ring"}
        = the free call (push + Telegram), {"kind": "check"} = only check the Twilio credentials (free)."""
        if COMMS is None:
            return jsonify({"error": "comms are off (comms.enabled in the config)"}), 400
        kind = str((request.get_json(silent=True) or {}).get("kind") or "phone")
        if kind == "check":
            return jsonify(COMMS.calls.twilio.check())
        if kind not in ("phone", "ring"):
            return jsonify({"error": "kind: phone, ring or check"}), 400
        result = COMMS.test_call(kind)
        return jsonify(result), (200 if result.get("ok") else 400)

    @app.route('/mode', methods=['GET'])
    def mode():
        if MODES is None:
            return jsonify({"error": "modes are off (modes.enabled in the config)"}), 400
        if MODES.current is None:
            MODES.tick()
        return jsonify({"mode": MODES.current, "reason": MODES.reason, "status": MODES.status_text()})
    print("server running...")
    waitress.serve(app, host=host, port=port)

if __name__ == "__main__":
    if MODES is not None and args.mode in ["server", "cli"]:
        MODES.start()  # watches for games, the schedule and work shifts
    if PC is not None and args.mode in ["server", "cli"] and sys.platform == "win32":
        PC.monitor.start()  # performance monitor (pc_control.monitor)
    if APPS is not None and args.mode in ["server", "cli"]:
        # e.g. the e-mail watcher that makes calendar events from new spreadsheets (if enabled)
        APPS.start_background(lambda: app_llm(API_KEY, API_TYPE, API_ENDPOINT),
                              notify=MODES.notify if MODES is not None else None,
                              paused=MODES.background_paused if MODES is not None else None)
    if COMMS is not None and args.mode == "server":
        COMMS.start()  # Telegram bot, the call page, the morning briefing and reminders
    if args.mode == "test":
        test()
    elif args.mode == "server":
        server()
    elif args.mode == "cli":
        cli()
