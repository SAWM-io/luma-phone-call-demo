"""Synthèse française locale. Un processus Kokoro chaud et des hésitations publiques."""
import asyncio
import io
import json
import os
from pathlib import Path
import struct
import sys
from typing import NamedTuple
import wave

RUNTIME = Path(os.environ.get("SAWM_LUMA_VOIX", Path.home() / "Library/Application Support/SAWM/Appel local-voix"))
FRAME = struct.Struct("!I")
MAX_AUDIO = 32 * 1024 * 1024


class Prosodie(NamedTuple):
    vitesse: float
    pause_phrase: float
    pause_proposition: float
    part_bella: float


TONS = {
    "chaleureux": Prosodie(.94, .22, .10, .20),
    "curieux": Prosodie(.99, .17, .085, .18),
    "enthousiaste": Prosodie(1.055, .15, .075, .24),
    "empathique": Prosodie(.90, .24, .115, .23),
    "pose": Prosodie(.92, .28, .14, .16),
    "pensif": Prosodie(.88, .23, .12, .19),
}
HESITATIONS = ("Hmm…", "Attendez…", "Voyons…", "Ah oui…", "Une seconde…")
_MOTS = {forme.removesuffix("…").casefold(): forme for forme in HESITATIONS}
_MOTS["hum"] = "Hmm…"


def hesitation(text):
    # Seules ces répliques fixes peuvent entrer dans le cache.
    return _MOTS.get(text.strip().rstrip(".…").strip().casefold())


def serve(model_dir):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_dir / "kokoro-v1.0.int8.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    model = Kokoro.from_session(session, str(model_dir / "voices-v1.0.bin"))
    siwis = model.get_voice_style("ff_siwis")
    bella = model.get_voice_style("af_bella")
    styles = {ton: (1 - p.part_bella) * siwis + p.part_bella * bella for ton, p in TONS.items()}
    output = sys.stdout.buffer
    for line in sys.stdin.buffer:
        try:
            phrase, ton = json.loads(line)
            p = TONS[ton]
            # Un murmure vocalisé court évite qu'eSpeak épelle les consonnes isolées.
            hum = phrase == HESITATIONS[0]
            samples, rate = model.create(
                "ˈœm" if hum else phrase, is_phonemes=hum,
                voice=styles[ton], lang="fr-fr", speed=p.vitesse,
                sentence_pause=p.pause_phrase, clause_pause=p.pause_proposition,
            )
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(np.rint(np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
            data = buffer.getvalue() if len(samples) else b""
        except (RuntimeError, ValueError, TypeError, IndexError, KeyError):
            data = b""
        output.write(FRAME.pack(len(data)))
        output.write(data)
        output.flush()


class VoixLuma:
    def __init__(self):
        self.proc = None
        self.lock = asyncio.Lock()
        self._hesitations = {}

    async def close(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.communicate()

    async def prechauffer(self):
        """Prépare le registre pensif hors du chemin de la réponse, une réplique à la fois."""
        for texte in HESITATIONS:
            await self.synthese(texte, "pensif")
            await asyncio.sleep(0)

    async def synthese(self, text, ton="chaleureux"):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("La synthèse attend du texte.")
        if not isinstance(ton, str) or ton not in TONS:
            ton = "chaleureux"
        fixe = hesitation(text)
        cle = (fixe, ton)
        # Cette lecture passe devant une synthèse qui occupe déjà le moteur.
        if fixe and cle in self._hesitations:
            return self._hesitations[cle]
        async with self.lock:
            if fixe and cle in self._hesitations:
                return self._hesitations[cle]
            try:
                async with asyncio.timeout(28):
                    if self.proc is None or self.proc.returncode is not None:
                        self.proc = await asyncio.create_subprocess_exec(
                            str(RUNTIME / "env/bin/python"), "-IB", str(Path(__file__).resolve()), str(RUNTIME / "modeles"),
                            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                    message = json.dumps([fixe or text, ton], ensure_ascii=False).encode("utf-8") + b"\n"
                    self.proc.stdin.write(message)
                    await self.proc.stdin.drain()
                    size, = FRAME.unpack(await self.proc.stdout.readexactly(FRAME.size))
                    if not 44 < size <= MAX_AUDIO:
                        raise ValueError("Synthèse vide ou trop longue.")
                    data = await self.proc.stdout.readexactly(size)
                    if fixe:
                        self._hesitations[cle] = data
                    return data
            except asyncio.CancelledError:
                await self.close()
                raise
            except (OSError, TimeoutError, EOFError, ValueError) as exc:
                await self.close()
                raise RuntimeError("La voix française de Luma est temporairement indisponible.") from exc


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
