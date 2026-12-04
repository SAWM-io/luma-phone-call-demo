"""Installe hors ligne le moteur de voix depuis les distributions déjà qualifiées sur ce Mac."""
import argparse
import base64
import csv
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

DEFAULT_TARGET = Path(os.environ.get("SAWM_LUMA_VOIX", Path.home() / "Library/Application Support/SAWM/Appel local-voix"))
PINS = {
    "attrs": "26.1.0", "cloudpickle": "3.1.3", "dlinfo": "2.0.0", "espeakng-loader": "0.2.4",
    "flatbuffers": "25.12.19", "joblib": "1.6.0", "kokoro-onnx": "0.6.1", "numpy": "2.4.6",
    "onnxruntime": "1.32.0", "packaging": "26.4", "phonemizer": "3.6.0", "protobuf": "7.36.2",
    "typing-extensions": "4.16.0",
}
MODELS = {
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}

def check_models(folder):
    for name, expected in MODELS.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Empreinte incohérente pour {name}")

def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

def wheel_from_install(dist, source, workshop):
    """Reconstitue les payloads pip locaux et vérifie chaque fichier avec le RECORD d’origine."""
    files = dist.files
    metadata_path = next(p for p in files if p.name == "METADATA" and p.parent.name.endswith(".dist-info"))
    stem = metadata_path.parent.name[:-len(".dist-info")]
    tags = [s[5:] for s in dist.read_text("WHEEL").splitlines() if s.startswith("Tag: ")]
    # Le seul paquet multi-tag est flatbuffers, dont les deux tags (py2, py3) ont la même ABI.
    tag = next((s for s in tags if s.startswith("py3-")), tags[0])
    wheel = workshop / f"{stem}-{tag}.whl"
    records = io.StringIO()
    writer = csv.writer(records, lineterminator="\n")
    with zipfile.ZipFile(wheel, "w") as output:
        for item in files:
            rel = Path(item)
            if rel.is_absolute():
                raise ValueError(f"Chemin absolu dans {stem}")
            if ".." in rel.parts:
                if str(rel).startswith("../../../bin/"):
                    continue  # pip recrée les lanceurs et leurs shebangs depuis les entry points
                raise ValueError(f"Chemin externe non prévu dans {stem}")
            if "__pycache__" in rel.parts or rel.suffix == ".pyc":
                continue
            if rel.parent.name.endswith(".dist-info") and rel.name in {"RECORD", "INSTALLER", "REQUESTED", "direct_url.json"}:
                continue
            path = (source / rel).resolve(strict=True)
            if not path.is_relative_to(source) or not item.hash or item.hash.mode != "sha256":
                raise ValueError(f"Fichier source non vérifiable dans {stem}: {rel}")
            content = path.read_bytes()
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
            if digest != item.hash.value or len(content) != item.size:
                raise ValueError(f"Fichier source modifié dans {stem}: {rel}")
            output.writestr(str(rel), content)
            writer.writerow([str(rel), "sha256=" + digest, len(content)])
        record = str(metadata_path.parent / "RECORD")
        writer.writerow([record, "", ""])
        output.writestr(record, records.getvalue())
    return wheel

def test_runtime(target):
    check_models(target / "modeles")
    test = """
from importlib import metadata
from pathlib import Path
import json, sys, sysconfig
import numpy, onnxruntime as ort
from kokoro_onnx import Kokoro
target = Path(sys.argv[1]).resolve()
assert Path(sys.prefix).resolve() == target/'env'
dists = json.loads(sys.argv[2])
site = Path(sysconfig.get_paths()['purelib']).resolve()
assert site.is_relative_to(target)
for name, version in dists.items():
    dist = metadata.distribution(name)
    assert dist.version == version and Path(dist.locate_file('')).resolve() == site
opt = ort.SessionOptions()
opt.intra_op_num_threads = 2
opt.inter_op_num_threads = 1
ort.disable_telemetry_events()
d = target/'modeles'
s = ort.InferenceSession(str(d/'kokoro-v1.0.int8.onnx'), sess_options=opt, providers=['CPUExecutionProvider'])
k = Kokoro.from_session(s, str(d/'voices-v1.0.bin'))
assert {'ff_siwis', 'af_bella'}.issubset(k.get_voices())
samples, rate = k.create('Bonjour, je suis Luma.', voice='ff_siwis', lang='fr-fr', speed=.93)
assert rate == 24000 and len(samples) > 10000 and numpy.isfinite(samples).all() and samples.std() > .01
"""
    subprocess.run([target/"env/bin/python", "-I", "-B", "-c", test, target, json.dumps(PINS)], check=True)

def install(target, source, models, python):
    envpython = target / "env/bin/python"
    receipt = target / "installation.json"
    if target.exists():
        if receipt.is_file() and json.loads(receipt.read_text()).get("mode") == "kokoro-offline-v1":
            test_runtime(target)
            return
        raise FileExistsError(f"Destination existante sans reçu de cet installateur : {target}")
    if source is None or models is None:
        raise ValueError("Une nouvelle installation utilise --source SITE_PACKAGES et --modeles DOSSIER.")
    if python is None:
        raise ValueError("Installez python3.11 dans le PATH ou indiquez son exécutable avec --python.")
    source = source.expanduser().resolve(strict=True)
    models = models.expanduser().resolve(strict=True)
    check_models(models)
    distributions = {canonical(d.metadata["Name"]): d for d in importlib.metadata.distributions(path=[str(source)])}
    for name, version in PINS.items():
        if name not in distributions or distributions[name].version != version:
            raise RuntimeError(f"Source requise : {name}=={version}")
    if subprocess.check_output([python, "-I", "-c", "import sys;print(sys.version_info[:2])"], text=True).strip() != "(3, 11)":
        raise ValueError("Python 3.11 requis")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(prefix="sawm-kokoro-wheels-") as temp:
            for name in PINS:
                wheel_from_install(distributions[name], source, Path(temp))
            subprocess.run([python, "-I", "-B", "-m", "venv", "--without-pip", target/"env"], check=True)
            # --isolated et les roues énumérées évitent toute résolution et tout téléchargement.
            subprocess.run([python, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
                            "--python", envpython, "install", "--quiet", "--no-cache-dir", "--no-index",
                            "--no-deps", "--no-compile", "--find-links", temp,
                            *(f"{name}=={version}" for name, version in PINS.items())], check=True)
        folder = target / "modeles"
        folder.mkdir()
        for name in MODELS:
            shutil.copyfile(models/name, folder/name)
        licenses = target / "licences"
        licenses.mkdir()
        shutil.copyfile(source/"packaging-26.4.dist-info/licenses/LICENSE.APACHE", licenses/"Apache-2.0.txt")
        shutil.copyfile(source/"kokoro_onnx-0.6.1.dist-info/licenses/LICENSE", licenses/"kokoro-onnx-MIT.txt")
        shutil.copyfile(source/"phonemizer-3.6.0.dist-info/licenses/LICENSE", licenses/"GPL-3.0.txt")
        (licenses/"SOURCES.txt").write_text(
            "Poids Kokoro-82M de hexgrad, version 1.0, Apache-2.0.\n"
            "https://huggingface.co/hexgrad/Kokoro-82M\n"
            "Distribution ONNX et styles du modèle : https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0\n"
            "kokoro-onnx : MIT, https://github.com/thewh1teagle/kokoro-onnx\n"
            "Phonemizer et eSpeak NG : GPL-3.0 ou ultérieure, https://github.com/espeak-ng/espeak-ng\n"
            "Autres mentions et licences dans les répertoires dist-info de l’environnement.\n"
        )
        test_runtime(target)
        receipt.write_text(json.dumps({"mode":"kokoro-offline-v1","paquets":PINS,"sha256":MODELS,
                                      "test_synthetique":"ff_siwis à 24 kHz"}, ensure_ascii=False, indent=2)+"\n")
    except BaseException:
        # Ce dossier vient d’être créé exclusivement par cet appel.
        shutil.rmtree(target)
        raise

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cible", "--target", type=Path, default=DEFAULT_TARGET)
    p.add_argument("--source", type=Path, help="site-packages du cache Python 3.11 préparé")
    p.add_argument("--modeles", type=Path, help="dossier du modèle ONNX et des voix")
    p.add_argument("--python", type=Path, default=shutil.which("python3.11"), help="exécutable Python 3.11 (par défaut : python3.11 du PATH)")
    args = p.parse_args()
    os.umask(0o077)
    install(args.cible.expanduser().absolute(), args.source, args.modeles, args.python.expanduser() if args.python else None)
    print("Moteur local vérifié :", args.cible)

if __name__ == "__main__":
    main()
