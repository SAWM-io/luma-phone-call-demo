"""Server-only Cartesia PCM streaming; no credentials or user audio reach the browser."""
import asyncio
import io
import json
import os
from pathlib import Path
import wave

import httpx

from voix_luma import MAX_AUDIO, VoixLuma, hesitation
from temps_reel import CALL_LANGUAGE

CONFIG = Path.home() / ".config/sawm/luma-cartesia.json"
RATE = 24000
VOICE = "47c38ca4-5f35-497b-b1a3-415245fb35e1"
# French delivery follows the wording and pacing. Cartesia documents explicit
# emotion tags as English-only, so they are deliberately not sent for French.
SPEED = {"chaleureux": 1.0, "curieux": 1.02, "enthousiaste": 1.06,
         "empathique": .96, "pose": .97, "pensif": .94}


class ErreurVoix(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__("La voix Cartesia est temporairement indisponible.")


def configuration(path=None):
    try:
        obj = json.loads(Path(path or os.getenv("LUMA_CARTESIA_CONFIG", CONFIG)).read_text())
        if not isinstance(obj, dict):
            obj = {}
    except (OSError, ValueError):
        obj = {}
    return {"api_key": os.getenv("CARTESIA_API_KEY") or obj.get("api_key", ""),
            "voice_id": os.getenv("CARTESIA_VOICE_ID") or obj.get("voice_id", VOICE),
            "model_id": os.getenv("CARTESIA_MODEL") or obj.get("model_id", "sonic-3.6"),
            "api_version": os.getenv("CARTESIA_API_VERSION") or obj.get("api_version", "2026-08-14")}


class VoixCartesia:
    sample_rate = RATE

    def __init__(self, config=None, client=None):
        self._config = config if config is not None else configuration()
        self._client = client
        self._hesitations = {}
        self.last_error = ""

    def status(self):
        return {"ok": bool(self._config.get("api_key")), "provider": "cartesia",
                "model": self._config["model_id"], "voice_id": self._config["voice_id"],
                "streaming": True, "sample_rate": RATE,
                "detail": self.last_error or "Cartesia · lecture en streaming"}

    def client(self):
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5, read=8, write=5, pool=5),
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4))
        return self._client

    async def prechauffer(self):
        # Prepare the shared transport without spending credits at startup.
        self.client()

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    async def flux(self, text, ton="chaleureux"):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("La synthèse attend du texte.")
        if not self._config.get("api_key"):
            raise ErreurVoix("cartesia_not_configured")
        language=CALL_LANGUAGE.get() if CALL_LANGUAGE.get() in {'fr','en'} else 'fr'
        fixed=hesitation(text)
        key = (language,fixed,ton)
        if fixed and key in self._hesitations:
            yield self._hesitations[key]
            return
        payload = {"model_id": self._config["model_id"], "transcript": text,
                   "voice": {"id": self._config["voice_id"]}, "language": language,
                   "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": RATE},
                   "generation_config": {"speed": SPEED.get(ton, 1.0)}}
        headers = {"Authorization": "Bearer " + self._config["api_key"],
                   "Cartesia-Version": self._config["api_version"]}
        emitted = False
        for attempt in range(2):
            total, pending, cache = 0, b"", bytearray()
            try:
                async with asyncio.timeout(45):
                    async with self.client().stream("POST", "https://api.cartesia.ai/tts/bytes",
                                                    headers=headers, json=payload) as response:
                        if response.status_code != 200:
                            # Do not log bodies, URLs with keys, or upstream headers.
                            if response.status_code >= 500 and not attempt:
                                continue
                            raise ErreurVoix("cartesia_http_" + str(response.status_code))
                        async for data in response.aiter_bytes():
                            total += len(data)
                            if total > MAX_AUDIO:
                                raise ErreurVoix("cartesia_audio_limit")
                            pending += data
                            even = len(pending) // 2 * 2
                            if not even:
                                continue
                            pcm, pending = pending[:even], pending[even:]
                            if fixed and total <= RATE * 2 * 6:
                                cache.extend(pcm)
                            emitted = True
                            self.last_error = ""
                            # Bound each frame, retaining sample boundaries.
                            for pos in range(0, len(pcm), 4096):
                                yield pcm[pos:pos + 4096]
                        if pending or not emitted:
                            raise ErreurVoix("cartesia_invalid_audio")
                if fixed and total <= RATE * 2 * 6:
                    self._hesitations[key] = bytes(cache)
                return
            except (httpx.HTTPError, TimeoutError):
                if not emitted and not attempt:
                    continue
                self.last_error = "cartesia_network"
                raise ErreurVoix(self.last_error) from None
            except ErreurVoix as exc:
                self.last_error = exc.code
                raise
        raise ErreurVoix("cartesia_unavailable")

    async def synthese(self, text, ton="chaleureux"):
        pcm = bytearray()
        async for part in self.flux(text, ton):
            pcm.extend(part)
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        return out.getvalue()


def creer_voix():
    config = configuration()
    provider = os.getenv("LUMA_TTS_PROVIDER", "auto")
    if provider == "cartesia" or provider == "auto" and config.get("api_key"):
        return VoixCartesia(config)
    return VoixLuma()
