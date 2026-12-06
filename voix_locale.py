"""Vérification de locuteur 1:1, locale. Audio PCM brut int16, mono, 16 kHz."""
from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile

_source = Path(__file__).resolve()
_default_project = _source.parents[2] if (_source.parents[2]/'output/prototype-voix-20261126').is_dir() else _source.parent
PROJECT = Path(os.getenv('SAWM_PROJECT_ROOT') or _default_project).expanduser().resolve()
PROTO = PROJECT / "output/prototype-voix-20261126"
PYTHON = PROTO / "env/bin/python"
MODEL = PROTO / "modeles/wespeaker_en_voxceleb_resnet34_LM.cmn.onnx"
MODEL_SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
THRESHOLD = 0.53  # seuil wideband du contrat Basira pour ce modèle
DIMENSION = 256
FORMAT = struct.Struct("<256d")
HEADER = b"SAWM-WESPEAKER-1\x00" + bytes.fromhex(MODEL_SHA256)
MIN_BYTES, MAX_BYTES = 3 * 32_000, 30 * 32_000
SCRIPT = Path(__file__).resolve()

class SignalInsuffisant(ValueError):
    pass

class MoteurIndisponible(RuntimeError):
    pass

def _validate_vector(data):
    if len(data) != FORMAT.size:
        raise MoteurIndisponible("Empreinte locale invalide.")
    values = FORMAT.unpack(data)
    norm = math.fsum(v*v for v in values)
    if not math.isfinite(norm) or abs(norm - 1) > 1e-5:
        raise MoteurIndisponible("Empreinte locale invalide.")
    return values

def _worker(extract):
    import numpy as np
    import sherpa_onnx
    with MODEL.open("rb") as model:
        if hashlib.file_digest(model, "sha256").hexdigest() != MODEL_SHA256 or sherpa_onnx.__version__ != "2.0.1":
            return 3
    engine = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=1, provider="cpu"))
    if engine.dim != DIMENSION:
        return 3
    if not extract:
        sys.stdout.buffer.write(b"pret")
        return 0
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    if not MIN_BYTES <= len(raw) <= MAX_BYTES or len(raw) % 2 or (raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"):
        return 2
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    frames = samples[:len(samples)//320*320].reshape(-1,320).astype(np.float64)
    if float(np.percentile(np.sqrt(np.square(frames).mean(axis=1)),95)) < 0.0001:
        return 2
    stream = engine.create_stream()
    stream.accept_waveform(sample_rate=16000, waveform=samples)
    stream.input_finished()
    if not engine.is_ready(stream):
        return 2
    vector = np.asarray(engine.compute(stream), dtype=np.float64)
    norm = float(np.linalg.norm(vector))
    if vector.shape != (DIMENSION,) or not np.isfinite(vector).all() or not 1e-6 < norm < 1e6:
        return 2
    sys.stdout.buffer.write((vector / norm).astype("<f8").tobytes())
    return 0

def _call(mode, pcm=b""):
    if mode == "--extract" and (not isinstance(pcm,bytes) or not MIN_BYTES <= len(pcm) <= MAX_BYTES or len(pcm) % 2):
        raise SignalInsuffisant("Fournir entre 3 et 30 secondes de parole PCM mono à 16 kHz.")
    try:
        process = subprocess.run([str(PYTHON),"-IB",str(SCRIPT),mode], input=pcm,
                                 capture_output=True, timeout=15, check=False)
    except (OSError,subprocess.TimeoutExpired):
        raise MoteurIndisponible("Vérification vocale locale indisponible.") from None
    if process.returncode == 2:
        raise SignalInsuffisant("Signal vocal inutilisable. Répéter dans un lieu calme.")
    if process.returncode:
        raise MoteurIndisponible("Vérification vocale locale indisponible.")
    return process.stdout

@lru_cache(maxsize=1)
def _ready(model_path, mtime, size):
    return _call("--probe") == b"pret"

class VoixLocale:
    def __init__(self, profile_dir: Path):
        self.root = Path(profile_dir)
        self.file = self.root / "empreinte-wespeaker-v1"

    def ready(self) -> bool:
        try:
            info = MODEL.stat()
            return _ready(MODEL,info.st_mtime_ns,info.st_size)
        except (OSError,MoteurIndisponible):
            return False

    def _ref(self):
        try:fd=os.open(self.file,os.O_RDONLY|os.O_NOFOLLOW)
        except FileNotFoundError:return None
        except OSError:raise MoteurIndisponible("Profil vocal local inaccessible.") from None
        with os.fdopen(fd,"rb") as src:
            meta=os.fstat(src.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_mode & 0o077:
                raise MoteurIndisponible("Protection du profil vocal local invalide.")
            data=src.read(len(HEADER)+FORMAT.size+1)
        if not data.startswith(HEADER):
            raise MoteurIndisponible("Version du profil vocal locale incompatible.")
        return _validate_vector(data[len(HEADER):])

    def enrolled(self) -> bool:
        return self._ref() is not None

    def enroll(self, pcm: bytes) -> None:
        data = _call("--extract",pcm)
        sample = _validate_vector(data)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder=self.root.lstat()
        if not stat.S_ISDIR(folder.st_mode) or folder.st_mode & 0o077:
            raise MoteurIndisponible("Le dossier du profil vocal doit être privé (0700).")
        fd,tmp=tempfile.mkstemp(dir=self.root,prefix=".empreinte-")
        try:
            with os.fdopen(fd,"wb") as dst:
                os.fchmod(dst.fileno(),0o600)
                dst.write(HEADER+data)
                dst.flush()
                os.fsync(dst.fileno())
            try:os.link(tmp,self.file)
            except FileExistsError:
                ref=self._ref()
                if ref is None or math.fsum(a*b for a,b in zip(ref,sample)) < THRESHOLD:
                    raise SignalInsuffisant("Un autre profil vocal est déjà enregistré.")
        finally:os.unlink(tmp)

    def score(self, pcm: bytes):
        ref=self._ref()
        if ref is None:return None
        candidate=_validate_vector(_call("--extract",pcm))
        return math.fsum(a*b for a,b in zip(ref,candidate))

    def identify(self, pcm: bytes) -> bool:
        score=self.score(pcm)
        return score is not None and score >= THRESHOLD

    def forget(self) -> None:
        self.file.unlink(missing_ok=True)

if __name__ == "__main__":
    if sys.argv[1:] not in (["--probe"],["--extract"]):sys.exit(3)
    try:code=_worker(sys.argv[-1]=="--extract")
    except Exception:code=3
    sys.exit(code)
