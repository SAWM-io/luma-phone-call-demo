"""Explicit pinned overlap assets. No inference runtime or startup installation.

Direct model downloads and pinned upstream cards stay in bounded RAM until
sizes and hashes pass. Only checked assets and a compiled notice are published.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_TARGET = Path.home() / "Library/Application Support/SAWM/Appel local/overlap"
MAX_DOWNLOAD = 32 * 1024 * 1024
MIN_FREE = 140 * 1024 * 1024
DETECTOR_URL = "https://huggingface.co/onnx-community/pyannote-segmentation-3.0/resolve/733a93b6473d019a773298e08cefa686894b1854/onnx/model.onnx"
SEPARATOR_URL = "https://huggingface.co/welcomyou/convtasnet-libri2mix-16k-onnx/resolve/da50e0fa7789356790994bc898290134fef5d42d/convtasnet_16k.onnx"
DETECTOR_SHA = "057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25"
SEPARATOR_SHA = "22185d8e13bf5251c0eeab09e52099ac76c063cd9a5e5df1f5c242f535f6f151"
DETECTOR_SIZE = 5_986_908
SEPARATOR_SIZE = 20_154_131
MODEL_CARDS = {
    "segmentation.README.md": (
        "https://huggingface.co/onnx-community/pyannote-segmentation-3.0/resolve/733a93b6473d019a773298e08cefa686894b1854/README.md",
        4418, "5caca54f4629125247e94da397f4f9ddb114622f58cbe0fc964664591d1b42d1"),
    "separation.README.md": (
        "https://huggingface.co/welcomyou/convtasnet-libri2mix-16k-onnx/resolve/da50e0fa7789356790994bc898290134fef5d42d/README.md",
        4032, "2a6f215e5bdeea3b5730f274b33d974c1e579044db751cc552f17fdb4769f0c6"),
}
NOTICE = """SAWM Luma overlap assets — upstream attribution and source declarations

Detection: ONNX Community's export of pyannote/segmentation-3.0.
Source: https://huggingface.co/onnx-community/pyannote-segmentation-3.0/tree/733a93b6473d019a773298e08cefa686894b1854
Original: https://huggingface.co/pyannote/segmentation-3.0
The pinned export card declares MIT; its exact text is segmentation.README.md.
MIT licence reference: https://opensource.org/license/mit

Separation: welcomyou's ONNX export of Joris Cosentino et al.'s
ConvTasNet_Libri2Mix_sepclean_16k, trained on Libri2Mix sepclean at 16 kHz.
Architecture: Conv-TasNet (Luo & Mesgarani, 2019), https://arxiv.org/abs/1809.07454
Training framework: Asteroid, https://github.com/asteroid-team/asteroid
Training mixtures: Libri2Mix, https://github.com/JorisCos/LibriMix
Export: https://huggingface.co/welcomyou/convtasnet-libri2mix-16k-onnx/tree/da50e0fa7789356790994bc898290134fef5d42d
Original: https://huggingface.co/JorisCos/ConvTasNet_Libri2Mix_sepclean_16k
The pinned export card declares CC-BY-SA-4.0; its exact text is separation.README.md.
Upstream licensing discrepancy: the original model card metadata declares
CC-BY-SA-4.0 while its explicit licence notice states CC-BY-SA-3.0. These source
declarations are recorded without re-licensing or interpreting their differences.
Original card: https://huggingface.co/JorisCos/ConvTasNet_Libri2Mix_sepclean_16k/blob/main/README.md
Licence references: https://creativecommons.org/licenses/by-sa/4.0/legalcode.en
and https://creativecommons.org/licenses/by-sa/3.0/legalcode

The model bytes and source cards are installed unchanged. This notice does not
adopt upstream performance claims as a guarantee for this application.
""".encode("utf-8")
ALLOWED_FILES = frozenset({"segmentation.onnx", "separation.onnx", "segmentation.README.md", "separation.README.md", "NOTICE.txt"})
MANIFEST_NAME = "installation.json"


class InstallationError(RuntimeError):
    pass


def files_pinned():
    files = {"segmentation.onnx": (DETECTOR_SIZE, DETECTOR_SHA),
             "separation.onnx": (SEPARATOR_SIZE, SEPARATOR_SHA),
             **{name: (size, digest) for name, (_url, size, digest) in MODEL_CARDS.items()},
             "NOTICE.txt": (len(NOTICE), hashlib.sha256(NOTICE).hexdigest())}
    if set(files) != ALLOWED_FILES:
        raise InstallationError("Liste de fichiers de modèles inattendue.")
    return files


def manifest():
    return {"format": "sawm-overlap-models/v2",
            "sources": {"segmentation": {"url": DETECTOR_URL, "sha256": DETECTOR_SHA,
                                         "size": DETECTOR_SIZE, "license": "MIT (upstream model card)"},
                        "separation": {"url": SEPARATOR_URL, "sha256": SEPARATOR_SHA,
                                       "size": SEPARATOR_SIZE, "license": "CC-BY-SA-4.0 (export card); see upstream discrepancy in NOTICE.txt"},
                        "model_cards": {name: {"url": url, "size": size, "sha256": digest}
                                        for name, (url, size, digest) in MODEL_CARDS.items()}},
            "files": {name: {"size": size, "sha256": digest} for name, (size, digest) in files_pinned().items()}}


def manifest_bytes():
    return (json.dumps(manifest(), sort_keys=True, indent=2) + "\n").encode("utf-8")


def destination(target):
    p = Path(target).expanduser().absolute()
    if p.is_symlink():
        raise InstallationError("La destination ne doit pas être un lien symbolique.")
    return p.parent.resolve() / p.name


def check_space(target, required=0):
    parent = target.parent
    while not parent.exists():
        parent = parent.parent
    if shutil.disk_usage(parent).free - required < MIN_FREE:
        raise InstallationError("Réserve disque insuffisante : conserver 140 Mio libres après installation.")


def _checked(data, expected_size, expected_hash):
    if len(data) != expected_size:
        raise InstallationError("Taille différente de la ressource épinglée.")
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise InstallationError("Empreinte différente de la ressource épinglée.")
    return data


def download(url, size, digest, budget, opener=None):
    if size > budget[0] or size > MAX_DOWNLOAD:
        raise InstallationError("Limite de téléchargement de 32 Mio dépassée.")
    request = urllib.request.Request(url, headers={"User-Agent": "SAWM-Luma-Overlap-Installer/1", "Accept-Encoding": "identity"})
    try:
        with (opener or urllib.request.urlopen)(request, timeout=30) as response:
            parsed = urllib.parse.urlsplit(response.geturl())
            host = parsed.hostname or ""
            if parsed.scheme != "https" or parsed.username or not (host == "huggingface.co" or host.endswith(".huggingface.co") or host.endswith(".hf.co")):
                raise InstallationError("Destination de téléchargement publique inattendue.")
            declared = response.headers.get("Content-Length")
            if declared is not None and (not declared.isdigit() or int(declared) != size):
                raise InstallationError("Taille annoncée différente de la ressource épinglée.")
            out = bytearray()
            while True:
                chunk = response.read(min(65536, size + 1 - len(out)))
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > size or len(out) > budget[0]:
                    raise InstallationError("Téléchargement plus volumineux que la ressource épinglée.")
            data = _checked(bytes(out), size, digest)
            budget[0] -= len(data)
            return data
    except urllib.error.URLError:
        raise InstallationError("Téléchargement public indisponible.") from None


def _regular_private(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
        raise InstallationError("Fichier de modèle non régulier ou permissions différentes de 0600.")
    return info


def verify(target=DEFAULT_TARGET):
    """Offline checks use compiled pins, never receipt-supplied file hashes."""
    target = destination(target)
    if not target.is_dir() or stat.S_IMODE(target.stat().st_mode) != 0o700:
        raise InstallationError("Dossier de modèles absent ou permissions différentes de 0700.")
    expected_names = set(files_pinned()) | {MANIFEST_NAME}
    actual_names = {p.name for p in target.iterdir()}
    if actual_names - expected_names - {"runtime"} or not expected_names.issubset(actual_names):
        raise InstallationError("Fichiers installés différents du manifeste épinglé.")
    runtime = target / "runtime"
    if runtime.is_symlink() or runtime.exists() and not runtime.is_dir():
        raise InstallationError("Le runtime séparé doit être un dossier régulier.")
    receipt = target / MANIFEST_NAME
    _regular_private(receipt)
    if receipt.stat().st_size != len(manifest_bytes()) or receipt.read_bytes() != manifest_bytes():
        raise InstallationError("Le manifeste installé ne correspond pas aux constantes épinglées.")
    for name, (size, digest) in files_pinned().items():
        path = target / name
        info = _regular_private(path)
        if info.st_size != size:
            raise InstallationError("Taille installée incohérente.")
        with path.open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if actual != digest:
            raise InstallationError("Empreinte installée incohérente.")
    return manifest()


def _write_private(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(data)


def install(target=DEFAULT_TARGET, *, allow_download=False, opener=None):
    target = destination(target)
    if target.exists():
        return verify(target)
    if not allow_download:
        raise InstallationError("Un téléchargement explicite est requis (--download).")
    required = sum(size for size, _ in files_pinned().values()) + len(manifest_bytes()) + 6 * 4096
    check_space(target, required)
    budget = [MAX_DOWNLOAD]
    detector = download(DETECTOR_URL, DETECTOR_SIZE, DETECTOR_SHA, budget, opener)
    separator = download(SEPARATOR_URL, SEPARATOR_SIZE, SEPARATOR_SHA, budget, opener)
    payloads = {"segmentation.onnx": detector, "separation.onnx": separator}
    for name, (url, size, digest) in MODEL_CARDS.items():
        if size > 16 * 1024:
            raise InstallationError("Fiche de modèle plus volumineuse que la limite explicite.")
        payloads[name] = download(url, size, digest, budget, opener)
    payloads.update({"NOTICE.txt": NOTICE, MANIFEST_NAME: manifest_bytes()})
    check_space(target, required)  # RAM-only validation precedes the first filesystem write.
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = Path(tempfile.mkdtemp(prefix="." + target.name + ".install-", dir=target.parent))
    try:
        os.chmod(stage, 0o700)
        for name, data in payloads.items():
            _write_private(stage / name, data)
        verify(stage)
        check_space(target)
        if target.exists() or target.is_symlink():
            raise InstallationError("La destination a été créée pendant l’installation.")
        os.rename(stage, target)
        return manifest()
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Installer explicitement ou vérifier hors ligne les modèles vocaux épinglés.")
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--download", action="store_true", help="Télécharger explicitement les modèles et leurs fiches publiques épinglées (moins de 32 Mio au total).")
    action.add_argument("--verify", action="store_true", help="Vérifier sans accès réseau.")
    args = parser.parse_args(argv)
    try:
        verify(args.target) if args.verify else install(args.target, allow_download=True)
    except (InstallationError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Modèles de chevauchement vérifiés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
