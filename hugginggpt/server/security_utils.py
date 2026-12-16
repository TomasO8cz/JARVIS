"""Bezpečnostní pomocné funkce pro HuggingGPT server (awesome_chat.py, models_server.py).

- ochrana proti SSRF (server nesmí na pokyn uživatele volat interní adresy)
- ochrana proti čtení libovolných souborů (lokální cesty jen z public/)
- jednoduchý rate limiter
"""
import io
import ipaddress
import os
import socket
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urljoin, urlparse

import requests
from PIL import Image

PUBLIC_ROOT = os.path.realpath("public")
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MB na jeden stažený soubor
MAX_REDIRECTS = 3
DOWNLOAD_TIMEOUT = 15


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
                or addr.is_reserved or addr.is_unspecified)


def validate_public_url(url: str) -> str:
    """Povolí jen http(s) URL, které míří na veřejnou IP. Jinak vyhodí ValueError."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only public http(s) URLs are allowed.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        raise ValueError("URL host cannot be resolved.")
    for info in infos:
        if not _is_public_ip(info[4][0]):
            raise ValueError("URL points to a non-public address.")
    return url


def safe_download(url: str) -> bytes:
    """Stáhne URL s kontrolou každého přesměrování, limitem velikosti a timeoutem."""
    for _ in range(MAX_REDIRECTS + 1):
        validate_public_url(url)
        with requests.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT, allow_redirects=False) as r:
            if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get("Location", ""))
                continue
            r.raise_for_status()
            data = b""
            for chunk in r.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Downloaded file is too large.")
            return data
    raise ValueError("Too many redirects.")


def safe_local_path(path: str) -> str:
    """Lokální soubor smí ležet jen uvnitř složky public/."""
    real = os.path.realpath(path)
    if real != PUBLIC_ROOT and not real.startswith(PUBLIC_ROOT + os.sep):
        raise ValueError("Local file access outside of public/ is not allowed.")
    return real


def safe_read(src: str) -> bytes:
    if src.startswith(("http://", "https://")):
        return safe_download(src)
    with open(safe_local_path(src), "rb") as f:
        return f.read(MAX_DOWNLOAD_BYTES + 1)[:MAX_DOWNLOAD_BYTES]


def safe_load_image(src: str) -> Image.Image:
    """Bezpečná náhrada diffusers.utils.load_image."""
    image = Image.open(io.BytesIO(safe_read(src)))
    image.load()
    return image.convert("RGB")


class RateLimiter:
    """Max `limit` požadavků za `window` sekund na jednu IP (v paměti, pro jeden proces)."""

    def __init__(self, limit: int = 30, window: int = 60):
        self.limit, self.window = limit, window
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True
