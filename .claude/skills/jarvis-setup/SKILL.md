---
name: jarvis-setup
description: Nastavení vývojového prostředí pro projekt JARVIS (microsoft/JARVIS – EasyTool, TaskBench, HuggingGPT) – instalace závislostí, ověřený setup script, potřebná síť, tajné klíče a proměnné. Použij, když uživatel chce rozjet, nainstalovat nebo připravit JARVIS (lokálně nebo v cloudovém environmentu), nebo když instalace závislostí JARVISe padá.
---

# JARVIS setup

Návod, jak připravit prostředí pro repozitář JARVIS. Ověřeno 2026-12-15 (Linux, uv, Node 22): celý skript proběhl za cca 2 minuty.

## Struktura projektu
| Část | Jazyk | Poznámka |
|---|---|---|
| `easytool/` | Python 3.13 | `openai==0.27.8`, `langchain==0.0.260`, `gdown` |
| `taskbench/` | **Python 3.9** | staré piny (`pandas==1.2.4`, `numpy==1.23.5`) se na novém Pythonu nezkompilují |
| `hugginggpt/web/` | Node (Vue 3 + Vite) | `npm install`, build přes `npx vite build` |
| `hugginggpt/server/` | Python + GPU | **nepouštět v běžném/cloudovém kontejneru** – potřebuje CUDA, torch, transformers/diffusers z gitu a desítky GB modelů |

## Postup
1. Spusť `scripts/setup.sh` z adresáře, který **obsahuje** checkout `JARVIS/` (ne zevnitř něj). Skript je idempotentní a části, které chybí, přeskočí.
2. Ověř instalaci:
   ```bash
   JARVIS/easytool/.venv/bin/python -c "import openai, langchain; print('easytool ok')"
   JARVIS/taskbench/.venv/bin/python -c "import datasets, pandas; print('taskbench ok')"
   (cd JARVIS/hugginggpt/web && npx vite build && rm -rf dist)
   ```
3. Pokud jde o cloudový environment, ulož skript jako jeho setup script (až po potvrzení uživatelem).

## Známé pasti
- **TaskBench + pyarrow:** `datasets==2.14.5` spadne s `module 'pyarrow' has no attribute 'PyExtensionType'`. Řešení: instalovat s `"pyarrow<15"` (skript to dělá).
- **TaskBench + Python:** použij `uv venv --python 3.9` – uv si Python 3.9 stáhne sám (z GitHub releases).
- **Web type-check:** `npm run build` (spouští `vue-tsc`) hlásí chyby JSX typů, které jsou v původním repu – pro build použij `npx vite build`.
- **`node_modules/`** není v původním `.gitignore` – přidej ho.

## Síť (pokud je omezená)
Balíčkové registry (PyPI, npm) povolené, navíc:
- `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com` – Python 3.9 pro uv a git závislosti
- `api.openai.com` – volání OpenAI (EasyTool, TaskBench, HuggingGPT)
- `huggingface.co` – modely, datasety, inference
- `drive.google.com`, `drive.usercontent.google.com` – `easytool/data_process.py` stahuje data přes gdown

## Tajné klíče a proměnné
- **OpenAI API klíč** (`api.openai.com`) – povinný. Kód čte `OPENAI_API_KEY` a vyžaduje prefix `sk-`.
- **Hugging Face token** (`huggingface.co`) – volitelný, `HUGGINGFACE_ACCESS_TOKEN` s prefixem `hf_`, nebo `huggingface.token` v `hugginggpt/server/configs/config.*.yaml`.
- **`RAPIDAPI_KEY`** – jen pro EasyTool/ToolBench; předává se jako parametr požadavku, ne v hlavičce.
- Klíče nikdy nedávej do kódu, configů v gitu ani do chatu. Když je ukládá proxy (cloudový environment), nastav do proměnných jen zástupné hodnoty se správným prefixem (`sk-placeholder`, `hf_placeholder`), aby kód prošel kontrolou prefixu.
