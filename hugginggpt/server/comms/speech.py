"""Speech for the phone channels: what Tomáš says (speech-to-text) and how Jarvis answers aloud.

- Speech-to-text runs on the PC with faster-whisper (free, offline after the first download).
  It reads Telegram voice messages (OGG/Opus) and the call page's recordings (MP4/AAC from
  Safari, WebM from other browsers) directly. On the RTX 4060 the `medium` model needs about
  1.5 GB of VRAM; in game mode it runs on the CPU so the game keeps the GPU.
- Text-to-speech uses Microsoft Edge's online voices (free, no key), Czech by default.
  Telegram shows a "voice message" only for OGG/Opus, so the MP3 is converted with ffmpeg
  when ffmpeg is installed; without it the answer goes as an audio file.
"""
import asyncio
import os
import re
import secrets
import shutil
import subprocess
import threading
import time

VOICES = {"cs": "cs-CZ-AntoninNeural", "en": "en-GB-RyanNeural"}


def speakable(text, limit=900):
    """Text without Markdown, links and file paths, short enough to listen to."""
    text = str(text or "")
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"(?<!\w)/(images|audios|videos)/\S+", " ", text)
    text = re.sub(r"[*_`#>|]+", " ", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:end + 1] if end > limit // 2 else cut.rstrip() + "…"
    return text


class Speech:
    def __init__(self, settings, logger, language="cs", gpu_busy=None, out_dir="data/comms/audio"):
        self.s = dict(settings or {})
        self.logger = logger
        self.language = "en" if str(language).startswith("en") else "cs"
        self.gpu_busy = gpu_busy or (lambda: False)  # True in game mode: keep the GPU for the game
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self._models = {}
        self._lock = threading.Lock()

    # --- speech to text ---
    def _model(self):
        from faster_whisper import WhisperModel  # pip install faster-whisper
        cfg = self.s.get("stt") or {}
        device = str(cfg.get("device") or "auto")
        if device == "auto":
            device = "cpu" if self.gpu_busy() else "cuda"
        name = cfg.get("model") or "medium"
        if device == "cpu":
            name = cfg.get("cpu_model") or "small"
        key = (name, device)
        with self._lock:
            if key not in self._models:
                compute = "int8_float16" if device == "cuda" else "int8"
                try:
                    self._models[key] = WhisperModel(name, device=device, compute_type=compute)
                except Exception as e:  # no CUDA runtime: fall back to the CPU
                    if device == "cpu":
                        raise
                    self.logger.warning(f"comms: whisper on GPU failed ({e}), using the CPU")
                    return self._cpu_model(cfg)
            return self._models[key]

    def _cpu_model(self, cfg):
        from faster_whisper import WhisperModel
        key = (cfg.get("cpu_model") or "small", "cpu")
        if key not in self._models:
            self._models[key] = WhisperModel(key[0], device="cpu", compute_type="int8")
        return self._models[key]

    def transcribe(self, path):
        """The words in an audio file ("" for silence)."""
        lang = (self.s.get("stt") or {}).get("language") or self.language
        segments, _ = self._model().transcribe(path, language=lang, vad_filter=True, beam_size=5)
        return " ".join(s.text.strip() for s in segments).strip()

    # --- text to speech ---
    def voice(self):
        tts = self.s.get("tts") or {}
        return tts.get("voice") or VOICES[self.language]

    def synthesize(self, text, fmt="mp3"):
        """Path of a new MP3 (fmt="mp3") or OGG/Opus voice file (fmt="ogg"; None if ffmpeg is missing)."""
        import edge_tts
        text = speakable(text)
        if not text:
            return None
        tts = self.s.get("tts") or {}
        name = secrets.token_urlsafe(18)
        mp3 = os.path.join(self.out_dir, name + ".mp3")
        communicate = edge_tts.Communicate(text, self.voice(), rate=tts.get("rate") or "+0%")
        asyncio.run(communicate.save(mp3))
        if fmt == "mp3":
            return mp3
        return self.to_ogg(mp3)

    def to_ogg(self, mp3):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        ogg = mp3[:-4] + ".ogg"
        result = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", mp3, "-c:a", "libopus", "-b:a", "32k", ogg],
                                capture_output=True, timeout=60)
        return ogg if result.returncode == 0 and os.path.exists(ogg) else None

    def cleanup(self, max_age_seconds=3600):
        """Delete spoken answers older than an hour (they hold private text)."""
        cutoff = time.time() - max_age_seconds
        for name in os.listdir(self.out_dir):
            path = os.path.join(self.out_dir, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass
