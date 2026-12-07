# JARVIS in the Claude app on iPhone

*[Česká verze](README.cs.md) (default)*

This connector makes JARVIS on your PC available in the Claude app on iPhone (and on claude.ai and Claude Desktop). Ask Claude on your phone "Have JARVIS draw a cat" or "What is the GPU temperature?"; Claude calls JARVIS on the PC and shows the result, images included.

```
iPhone (Claude app) → Anthropic → HTTPS (Tailscale Funnel) → your PC: jarvis_mcp.py :8010 → JARVIS :8004, Ollama :11434
```

The Claude app itself cannot be extended or enlarged: the connector is just your PC's address added in Claude. For a local AI on the phone itself, see the end.

## Tools

| Tool | What it does |
| - | - |
| `ask_jarvis` | Sends a request to JARVIS (planning, expert models: images, speech, OCR, ...). Generated images come back in the chat. |
| `ask_local_model` | Quick question to the local Ollama model. Free, uses no Claude Pro limit. |
| `jarvis_status` | Are JARVIS, the models and Ollama running? CPU, RAM, GPU use. |
| `run_pc_action` | Runs only actions you allow in `config.yaml` (lock, sleep, ...). Never arbitrary commands. |
| `get_jarvis_file` | Returns an image generated earlier from `public/`. |

## Setup

1. Install **Tailscale** (free) from <https://tailscale.com/download> and sign in. Funnel gives the PC a public HTTPS address `https://<pc>.<tailnet>.ts.net` with no domain and no router ports. The first `tailscale funnel` shows a link to enable Funnel and HTTPS.
2. Find the PC's name with `tailscale status --self`, e.g. `my-pc.tail1234.ts.net`.
3. In `hugginggpt\remote`, copy `config.example.yaml` to `config.yaml`, set `public_url: https://my-pc.tail1234.ts.net` and `language: en` if you want English. Keep only the `actions` you want.
4. Run `.\start_remote.ps1` in PowerShell in `hugginggpt\remote`. The first run creates a venv, installs the requirements and asks for a **password** (at least 12 characters). Then it starts Funnel and the server.
5. JARVIS (`python awesome_chat.py --config configs/config.pc.yaml --mode server` in `hugginggpt\server`) and Ollama must run too.

## Add it to Claude

1. On claude.ai or in the app: **Settings → Connectors → Add custom connector**.
2. Name `JARVIS`, URL `https://my-pc.tail1234.ts.net/mcp`. Leave the OAuth client fields empty.
3. Click **Connect**, enter the password on the JARVIS page, click **Allow**.
4. The connector then shows in the Claude iPhone app on the same account. Turn it on in a chat from the tools menu.

## JARVIS web app in Safari

1. Build it once on the PC (needs Node.js): in `hugginggpt\web` run `npm install` and `npm run build:phone` (`start_remote.ps1` does it when it finds Node.js).
2. On the iPhone open `https://my-pc.tail1234.ts.net/app/` in Safari and enter the password.
3. Share → **Add to Home Screen** for a full-screen JARVIS app.

## PocketPal AI (on-phone AI + JARVIS)

1. On the PC: `.venv\Scripts\python jarvis_mcp.py --new-api-key` (shown once).
2. In PocketPal: **Models → Add server**, URL `https://my-pc.tail1234.ts.net/v1`, the API key.
3. Pick model `jarvis` (all of JARVIS) or `llama3.1:8b` (the PC's local model).

Not possible: PocketPal does not show images JARVIS creates (use the web app or Claude); JARVIS using the phone's model needs PocketPal Plus' Local API server, which iOS suspends in the background, so it is not a reliable fallback.

## Renaming the assistant

The name comes from `assistant_name` in `server/configs/config.pc.yaml` (or `remote/config.yaml` to override it for the phone); restart `jarvis_mcp.py` after changing it. The name then shows in the Claude connector, the sign-in page, the web app (title, greeting, home-screen icon; no rebuild needed) and in PocketPal as model `friday`; `jarvis` keeps working.

## Security

- Only port 8010 (this connector) is public. JARVIS (8004), the models (8005) and Ollama stay on the PC. Never publish 8004: the JARVIS server has no sign-in.
- OAuth 2.1 with PKCE. Only the Claude apps (`claude.ai` callback) and Claude Code can register.
- Password stored as a PBKDF2 hash; 5 wrong passwords lock sign-in for 15 minutes.
- Tokens stored as hashes; access tokens last 1 hour, refresh tokens 30 days and rotate on each use.
- Lost phone: `python jarvis_mcp.py --sign-out-all` (also deletes API keys), and `--set-password` for a new password.
- Web app: HttpOnly/Secure cookie scoped to `/app`, cross-site requests refused, strict CSP, answers rendered as text.
- PocketPal API: API key required (stored as a hash); only messages are forwarded.
- Set `http_listen.host: 127.0.0.1` in `server/configs/config.pc.yaml` so JARVIS is not reachable even on your home network.

## Alternative: Cloudflare Tunnel

With your own domain on Cloudflare: `cloudflared tunnel create jarvis`, route `jarvis.your-domain.com` to it with `service: http://localhost:8010`, and set `public_url` to that address. Quick tunnels (`trycloudflare.com`) change address on every start and do not fit.

## Local AI on the iPhone (offline)

Use a separate app: **PocketPal AI** (free, open source, GGUF, also connects to JARVIS as above) or **Locally AI** (free, Apple MLX). The iPhone 17 has 8 GB of RAM (17 Pro 12 GB), so 3–4B models (Qwen3 4B, Gemma 3 4B, 2–3 GB each) run well, up to 8B on the Pro. The 20 GB is room for several models; bigger models would not fit in the phone's memory.
