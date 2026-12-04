# Installer Luma sur Mac

La configuration testée est un Mac Apple Silicon sous macOS 26, avec les outils de compilation Apple pour macOS 26, Python 3.14 pour le serveur et CPython 3.11 pour Kokoro. Exécutez les commandes depuis la racine du dépôt dans Terminal. Prévoyez un navigateur avec accès au micro et une sortie audio. Les services hébergés Basira et DeepSeek demandent des accès distincts.

## Serveur et transcription française

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
xcrun swiftc -O -parse-as-library transcrire.swift -o transcrire
./transcrire --probe
```

Si `xcrun` manque, installez les outils Apple avec `xcode-select --install`. Le dernier contrôle doit afficher `Apple SpeechTranscriber` ou `Apple DictationTranscriber` suivi d’une locale française. Si le français est absent, activez la dictée française dans Réglages Système → Clavier → Dictée et relancez le contrôle après installation des ressources de langue.

## Voix française de Kokoro

L’installateur utilise CPython 3.11 avec pip 22.3 ou ultérieur. Il vérifie les empreintes des deux fichiers de modèle, les versions des treize paquets et leurs fichiers, puis synthétise une phrase à 24 kHz. Il installe le moteur dans `~/Library/Application Support/SAWM/Appel local-voix`. Pour changer cet emplacement, exportez `SAWM_LUMA_VOIX` avec un chemin absolu avant l’installation et le lancement.

### À partir d’un cache préparé

Il faut le `site-packages` d’un environnement CPython 3.11 de la même architecture, contenant les versions de `PINS` dans `installer_voix.py`, et le dossier contenant `kokoro-v1.0.int8.onnx` et `voices-v1.0.bin`. Remplacez les deux chemins dans cette commande.

```sh
.venv/bin/python installer_voix.py \
  --python "$(command -v python3.11)" \
  --source '/chemin/du/cache/env/lib/python3.11/site-packages' \
  --modeles '/chemin/du/cache/modeles'
```

Une fois le moteur installé, `.venv/bin/python installer_voix.py` rejoue le contrôle et la synthèse en utilisant le reçu existant.

### Sur un Mac neuf

Préparez un cache temporaire. Les versions viennent directement de l’installateur. Les deux téléchargements de modèle représentent environ 115 Mio. Le moteur fonctionne ensuite en local.

```sh
cache_luma=$(mktemp -d)
python3.11 -m venv "$cache_luma/env"
.venv/bin/python -B -c 'from installer_voix import PINS; print("\n".join(f"{n}=={v}" for n,v in PINS.items()))' > "$cache_luma/paquets.txt"
"$cache_luma/env/bin/python" -m pip install --no-deps --only-binary=:all: -r "$cache_luma/paquets.txt"
site_luma=$("$cache_luma/env/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
mkdir "$cache_luma/modeles"
release_luma=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
curl -fL "$release_luma/kokoro-v1.0.int8.onnx" -o "$cache_luma/modeles/kokoro-v1.0.int8.onnx"
curl -fL "$release_luma/voices-v1.0.bin" -o "$cache_luma/modeles/voices-v1.0.bin"
.venv/bin/python installer_voix.py --python "$cache_luma/env/bin/python" \
  --source "$site_luma" --modeles "$cache_luma/modeles"
```

Conservez le Python 3.11 de base utilisé pour créer le cache. Une fois la synthèse vérifiée, le dossier temporaire peut être supprimé. Les poids Kokoro-82M sont sous Apache 2.0, la bibliothèque `kokoro-onnx` sous MIT, et Phonemizer et eSpeak NG sous GPL. L’installateur conserve les notices dans le dossier `licences` du moteur. [Fiche des poids](https://huggingface.co/hexgrad/Kokoro-82M) · [Distribution ONNX et voix](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) · [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx/blob/main/LICENSE) · [Phonemizer](https://github.com/bootphon/phonemizer/blob/master/LICENSE) · [eSpeak NG](https://github.com/espeak-ng/espeak-ng/blob/master/COPYING)

## Accès et lancement

Dans l’environnement du processus, fournissez `DEEPSEEK_API_KEY` ainsi que `SAWM_BASIRA_SPACE_ID` et `SAWM_BASIRA_API_KEY`, ou les deux clés distinctes `SAWM_BASIRA_READ_KEY` et `SAWM_BASIRA_WRITE_KEY`. Une autre possibilité pour Basira est de définir `SAWM_BASIRA_CONFIG` avec le chemin absolu d’un JSON privé hors dépôt, de mode `0600`, contenant `space_id` et `api_key`, ou `space_id`, `read_key` et `write_key`.

```sh
./Lancer.command
```

Le lanceur ouvre le téléphone sur `http://127.0.0.1:8791` et réutilise la ligne si cette version tourne déjà. Pour démarrer depuis Terminal et ouvrir le navigateur vous-même, utilisez `./Lancer.command --sans-fenetre`. Si le micro reste bloqué, vérifiez sa permission dans les réglages du site et dans Réglages Système → Confidentialité et sécurité → Microphone. Le journal de lancement est dans `~/Library/Application Support/SAWM/Appel local/service.log`.

## Tests locaux

Les tests Python ci-dessous utilisent des services simulés et de la voix synthétique. Le test de transcription utilise la voix système française et `ffmpeg` disponible dans le `PATH`.

```sh
.venv/bin/python -m unittest test_memoire test_modele test_serveur test_experience_luma test_voix_luma
```

Le test facultatif `test_voix_locale` couvre les anciens profils WeSpeaker. Pour le rejouer, définissez `SAWM_PROJECT_ROOT` vers l’arborescence historique contenant `output/prototype-voix-20261126/env/bin/python` et `output/prototype-voix-20261126/modeles/wespeaker_en_voxceleb_resnet34_LM.cmn.onnx`, puis exécutez `.venv/bin/python -m unittest test_voix_locale`. Il utilise les voix système Thomas et Amélie.

Pour le parcours navigateur, installez Node.js, Google Chrome et Playwright. Le test simule le microphone et les services, avec la voix Kokoro locale pour la vérification d’écho. `CHROME_PATH` permet de choisir un autre exécutable Chrome.

```sh
outils_ui=$(mktemp -d)
npm install --prefix "$outils_ui" playwright
export PLAYWRIGHT_MODULE="$outils_ui/node_modules/playwright"
export PYTHON="$PWD/.venv/bin/python"
node tests_ui/incidents.cjs
node tests_ui/parcours.cjs
```
