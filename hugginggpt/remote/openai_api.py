"""OpenAI-compatible API for chat apps on the phone, such as PocketPal AI (remote server).

    <public_url>/v1/models
    <public_url>/v1/chat/completions      (stream true or false)

Models: `jarvis` (the whole JARVIS: planning, expert models) and the Ollama model of the PC.
Every call needs `Authorization: Bearer <API key>`; create the key with
`python jarvis_mcp.py --new-api-key` (shown once, stored only as a hash).
"""

from __future__ import annotations

import json
import time
import uuid

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from oauth import OwnerOAuthProvider

MAX_BODY = 2_000_000


def _error(message: str, status: int, kind: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": kind}}, status)


def register(mcp, provider: OwnerOAuthProvider, *, jarvis_url: str, ollama_url: str, ollama_model: str,
             timeout: float, jarvis_model: str = "jarvis") -> None:
    jarvis_models = {jarvis_model, "jarvis"}  # "jarvis" keeps working after a rename

    def authorized(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        key = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
        return provider.api_key_valid(key)

    def text_of(content) -> str:
        # OpenAI content can be a string or a list of parts; JARVIS and Ollama get the text
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        return ""

    @mcp.custom_route("/v1/models", methods=["GET"], include_in_schema=False)
    async def models(request: Request) -> Response:
        if not authorized(request):
            return _error("Invalid API key", 401, "authentication_error")
        now = int(time.time())
        return JSONResponse({"object": "list", "data": [
            {"id": jarvis_model, "object": "model", "created": now, "owned_by": "jarvis"},
            {"id": ollama_model, "object": "model", "created": now, "owned_by": "ollama"}]})

    @mcp.custom_route("/v1/chat/completions", methods=["POST"], include_in_schema=False)
    async def chat(request: Request) -> Response:
        if not authorized(request):
            return _error("Invalid API key", 401, "authentication_error")
        body = await request.body()
        if len(body) > MAX_BODY:
            return _error("Request too large", 413)
        try:
            data = json.loads(body)
        except ValueError:
            return _error("Invalid JSON", 400)
        messages = [{"role": m.get("role"), "content": text_of(m.get("content"))}
                    for m in (data.get("messages") or []) if isinstance(m, dict)
                    and m.get("role") in ("system", "user", "assistant")][-30:]
        if not messages:
            return _error("messages is empty", 400)
        model = data.get("model") or jarvis_model
        stream = bool(data.get("stream"))
        created = int(time.time())
        cid = f"chatcmpl-{uuid.uuid4().hex}"

        if model in jarvis_models:
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    r = await client.post(f"{jarvis_url}/hugginggpt",
                                          json={"messages": [m for m in messages if m["role"] != "system"]})
                    r.raise_for_status()
                    answer = r.json().get("message") or json.dumps(r.json().get("error"), ensure_ascii=False)
            except (httpx.HTTPError, ValueError) as e:
                return _error(f"JARVIS is not reachable on the PC ({type(e).__name__})", 502, "server_error")
            if not stream:
                return JSONResponse({"id": cid, "object": "chat.completion", "created": created, "model": model,
                                     "choices": [{"index": 0, "finish_reason": "stop",
                                                  "message": {"role": "assistant", "content": answer}}],
                                     "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

            async def one_chunk():
                for delta, finish in (({"role": "assistant", "content": answer}, None), ({}, "stop")):
                    chunk = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                    yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(one_chunk(), media_type="text/event-stream")

        # any other model name runs on the PC's Ollama model (a phone app may send its own names)
        payload = {"model": ollama_model, "messages": messages, "stream": stream}
        for key in ("temperature", "top_p", "max_tokens", "stop", "seed"):
            if key in data:
                payload[key] = data[key]
        if not stream:
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    r = await client.post(f"{ollama_url}/v1/chat/completions", json=payload)
                return Response(r.content, r.status_code, media_type="application/json")
            except httpx.HTTPError as e:
                return _error(f"Ollama is not reachable on the PC ({type(e).__name__})", 502, "server_error")

        client = httpx.AsyncClient(timeout=timeout)
        try:
            upstream = await client.send(client.build_request("POST", f"{ollama_url}/v1/chat/completions",
                                                              json=payload), stream=True)
        except httpx.HTTPError as e:
            await client.aclose()
            return _error(f"Ollama is not reachable on the PC ({type(e).__name__})", 502, "server_error")

        async def relay():
            try:
                async for part in upstream.aiter_raw():
                    yield part
            finally:
                await upstream.aclose()
                await client.aclose()
        return StreamingResponse(relay(), status_code=upstream.status_code, media_type="text/event-stream")
