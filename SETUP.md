# Set up Luma on a Mac

The tested configuration is Apple Silicon with macOS 26, Apple’s macOS 26 build tools, Python 3.14 for the server and CPython 3.11 for Kokoro. Run the commands in Terminal from the repository root. You need a browser with microphone access, audio output and separate credentials for Basira and DeepSeek.

## Server and French speech recognition

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
xcrun swiftc -O -parse-as-library transcrire.swift -o transcrire
./transcrire --probe
```

If xcrun is missing, run `xcode-select --install`. The probe should report Apple SpeechTranscriber or Apple DictationTranscriber and a French locale. If French is missing, enable French dictation under System Settings → Keyboard → Dictation and rerun the probe once the language resources are installed.

## French speech synthesis

The installer requires CPython 3.11 and pip 22.3 or later. It verifies both model file hashes and the 13 pinned packages, then synthesises a French phrase at 24 kHz. The default runtime directory is `~/Library/Application Support/SAWM/Appel local-voix`. To choose another directory, export an absolute path in `SAWM_LUMA_VOIX` before installing and launching.

### Install from a prepared cache

Supply a CPython 3.11 site-packages directory for the same architecture with the versions in `installer_voix.py`, and a folder containing `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin`. Replace the example paths below.

```sh
.venv/bin/python installer_voix.py \
  --python "$(command -v python3.11)" \
  --source '/path/to/cache/env/lib/python3.11/site-packages' \
  --modeles '/path/to/cache/modeles'
```

On an existing installation, run `.venv/bin/python installer_voix.py` to verify the runtime and synthesise a test phrase.

### Install on a new Mac

Prepare a temporary cache. This uses the package versions in the installer. The two model downloads total about 115 MiB. Synthesis runs locally after installation.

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

Keep the base CPython 3.11 installation. After verifying synthesis, you can remove the temporary cache. Kokoro-82M weights are distributed under Apache 2.0, kokoro-onnx under MIT, and Phonemizer and eSpeak NG under GPL. The installer retains their notices in the runtime’s licences folder. [Model card](https://huggingface.co/hexgrad/Kokoro-82M) · [ONNX model and voices](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) · [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx/blob/main/LICENSE) · [Phonemizer](https://github.com/bootphon/phonemizer/blob/master/LICENSE) · [eSpeak NG](https://github.com/espeak-ng/espeak-ng/blob/master/COPYING)

## Credentials and launch

Set `DEEPSEEK_API_KEY` and `SAWM_BASIRA_SPACE_ID` in the server process environment. For Basira use `SAWM_BASIRA_API_KEY` or separate `SAWM_BASIRA_READ_KEY` and `SAWM_BASIRA_WRITE_KEY`. Alternatively, point `SAWM_BASIRA_CONFIG` at a private JSON file outside the repository (mode 0600) with space_id and api_key, or space_id, read_key and write_key.

```sh
./Start.command
```

The launcher opens the phone at http://127.0.0.1:8791. If this version is already running, it reuses the local line. To open the browser yourself, run `./Start.command --sans-fenetre`. Check microphone permissions both for the site and in System Settings → Privacy & Security → Microphone. The launch log is at `~/Library/Application Support/SAWM/Appel local/service.log`.

## Local tests

These Python tests use simulated services and synthetic speech. The transcription test requires a French system voice and ffmpeg on the PATH.

```sh
.venv/bin/python -m unittest test_memoire test_modele test_serveur test_experience_luma test_voix_luma
```

The optional test_voix_locale suite covers legacy WeSpeaker profiles. Set SAWM_PROJECT_ROOT to the existing project containing output/prototype-voix-20261126/env/bin/python and output/prototype-voix-20261126/modeles/wespeaker_en_voxceleb_resnet34_LM.cmn.onnx, then run `.venv/bin/python -m unittest test_voix_locale`. It uses the Thomas and Amélie system voices.

The browser tests require Node.js, Chrome and Playwright. They simulate the microphone and services and use local Kokoro speech for the echo test. Set CHROME_PATH to use a different Chrome executable.

```sh
outils_ui=$(mktemp -d)
npm install --prefix "$outils_ui" playwright
export PLAYWRIGHT_MODULE="$outils_ui/node_modules/playwright"
export PYTHON="$PWD/.venv/bin/python"
node tests_ui/incidents.cjs
node tests_ui/parcours.cjs
```
