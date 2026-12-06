# Set up Luma on a Mac

The tested configuration is Apple Silicon with macOS 26, Apple’s macOS 26 build tools and Python 3.14 for the server. Run the commands in Terminal from the repository root. You need a browser with microphone access, audio output and separate credentials for Basira, DeepSeek and, when selected, Cartesia. The optional local Kokoro engine requires CPython 3.11.

## Server and installed speech assets

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
xcrun swiftc -O -parse-as-library transcrire.swift -o transcrire
xcrun swiftc -O -parse-as-library transcrire_flux.swift -o transcrire_flux
./transcrire --probe
./transcrire --list-locales
./transcrire --locale en-US --probe
```

If xcrun is missing, run `xcode-select --install`. The probe should report Apple SpeechTranscriber or Apple DictationTranscriber and a French locale. If French is missing, enable French dictation under System Settings → Keyboard → Dictation and rerun the probe once the language resources are installed.

## Speech synthesis

### Cartesia live streaming

Keep the key on the server. Set `CARTESIA_API_KEY` in the launch environment, or create `~/.config/sawm/luma-cartesia.json` outside the checkout with mode `0600`:

```json
{
  "api_key": "YOUR_CARTESIA_API_KEY",
  "voice_id": "47c38ca4-5f35-497b-b1a3-415245fb35e1",
  "model_id": "sonic-3.6",
  "api_version": "2026-08-14"
}
```

`LUMA_CARTESIA_CONFIG` overrides that path. `CARTESIA_VOICE_ID`, `CARTESIA_MODEL` and `CARTESIA_API_VERSION` override individual values. Automatic selection uses Cartesia when a key is configured; `LUMA_TTS_PROVIDER=cartesia` requires it explicitly, and `LUMA_TTS_PROVIDER=local` selects Kokoro. A configured Cartesia failure is reported; it does not silently change the selected voice. Startup itself spends no TTS credits.

Replace the example `voice_id` with your selected voice. Cartesia receives the current conversation language (`fr` or `en`) and returns 24 kHz mono PCM16. The server forwards chunks from the [Cartesia streaming bytes endpoint](https://docs.cartesia.ai/api-reference/tts/bytes) as they arrive. The browser decodes sample-aligned frames progressively with an 80 ms initial scheduling reserve and a shared audio timeline. Barge-in aborts the browser fetch, scheduled audio and the corresponding server/provider stream. Only fixed public fillers can be cached in RAM, separated by language. The browser receives neither the key nor raw provider responses. Cartesia receives Luma's response text, including authorized recalled content used in that answer; microphone samples remain in the existing transcription/Basira pipeline.

Sonic interprets French wording and pacing naturally. Explicit emotion tags are not sent: Cartesia documents those controls as English-only. Tone changes adjust speaking speed within the documented range. They are delivery guidance, not a claim of subjective feelings. See [Cartesia's delivery controls](https://docs.cartesia.ai/build-with-cartesia/capability-guides/volume-speed-emotion).

### Optional local Kokoro engine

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

The launcher opens the phone at http://127.0.0.1:8791. Select **Français ou langue du rappel**, **Français** or **English** before ringing. The default uses French for a new conversation and retains an explicit callback's language. You can also ask to switch language during the conversation without changing the speaker or current topic. If this version is already running, it reuses the local line. To open the browser yourself, run `./Start.command --sans-fenetre`. Check microphone permissions both for the site and in System Settings → Privacy & Security → Microphone. The launch log is at `~/Library/Application Support/SAWM/Appel local/service.log`.

## Local tests

These Python tests use simulated services and synthetic speech. The transcription test requires a French system voice and ffmpeg on the PATH.

```sh
.venv/bin/python -m unittest discover -p 'test_*.py'
```

The optional test_voix_locale suite covers legacy WeSpeaker profiles. Set SAWM_PROJECT_ROOT to the existing project containing output/prototype-voix-20261126/env/bin/python and output/prototype-voix-20261126/modeles/wespeaker_en_voxceleb_resnet34_LM.cmn.onnx, then run `.venv/bin/python -m unittest test_voix_locale`. It uses the Thomas and Amélie system voices.

The browser tests require Node.js, Chrome and Playwright. They simulate the microphone and services and use local Kokoro speech for the echo test. Set CHROME_PATH to use a different Chrome executable.

```sh
outils_ui=$(mktemp -d)
npm install --prefix "$outils_ui" playwright
export PLAYWRIGHT_MODULE="$outils_ui/node_modules/playwright"
export PYTHON="$PWD/.venv/bin/python"
node tests_ui/parcours.cjs
node tests_ui/progressive.cjs
```

## Optional services and deadlines

| Setting | Default | Purpose |
| --- | --- | --- |
| `SAWM_APPEL_CONTACT` | `Camille` on a new line | Expected demonstration contact; an existing line retains its name |
| `BRAVE_SEARCH_API_KEY` | unset | Broad public web search; otherwise actual Wikipedia search |
| `LUMA_DOCUMENTS_DIR` | unset | Explicitly authorized local `.txt` / `.md` directory; symlinks are skipped |
| `LUMA_RECALL_MODE` | `tsst` | Native TSST; `classic` selects classic recall |
| `LUMA_RECALL_DEADLINE` | `1.5` seconds | Foreground wait; a late result can be used if still relevant |
| `LUMA_VOICE_DEADLINE` | `2.5` seconds | Established-call speaker check deadline |
| `LUMA_TOKEN_DEADLINE` | `6` seconds | Provider connection/stream read timeout |
| `LUMA_GENERATION_DEADLINE` | `18` seconds | Entire generation, including the optional opinion annex |
| `LUMA_TIMEZONE` | `Europe/Paris` | Explicit historical-date cutoff |

These are time budgets, not latency promises. The first sentence can play before the final opinion annex is complete. A reply is never called durably saved merely because generation finished.

## Upgrade and rollback

End the local call before upgrading. Install pinned requirements, rebuild the Swift helpers when their sources changed, then run `./Start.command`. The v24 launcher recognizes versions 1–23, verifies that the listening process belongs to this exact checkout and OS user, and replaces the older local simulator. It reuses an existing v24 service. The owner profile and private journal are preserved; the production Basira service is separate. Do not run a second copy against the same profile for benchmarks.

The **Chronologie des traitements** panel and **Télécharger les logs de cet appel** export show metadata-only stage timings across speaker changes. Private rotating files are `trace-appel.jsonl` and `trace-appel.1.jsonl` under the state directory, capped at 512 KiB each with mode 0600. Logging failure increments a diagnostic counter and never stops speech. Do not publish the separate service log or journal as a substitute for this sanitized export.

Before upgrading an existing deployment, back up the private state with SQLite's backup API and copy the voice profile JSON into a private directory. Keep credentials and backups outside Git. To roll back, stop the local launcher-owned process and run the previous code with its compatible state backup. Do not delete the live Basira voiceprint as a rollback step.

The new WebSocket route requires the pinned `websockets` dependency. The file-ASR fallback works if the streaming helper is missing, but that is degraded operation, not a successful streaming deployment.

### Short-turn speaker continuity

On an existing SAWM Mac, the pinned legacy WeSpeaker runtime is reused automatically. On another machine, set `LUMA_SPEAKER_PYTHON` to a CPython 3.11 environment with `sherpa-onnx==2.0.1`, and `LUMA_SPEAKER_MODEL` to `wespeaker_en_voxceleb_resnet34_LM.cmn.onnx`. The model must match SHA-256 `ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b`. The server reports `voice_continuity_available`. Without this runtime, it still uses remote Basira verification and abstains on short samples.

`LUMA_HISTORY_DEADLINE` controls the foreground wait for an explicit historical lookup (4 seconds by default). Recent verified local episodes remain usable while Cloud ingestion or a deep recall is pending. A lookup can search at most 320 native evidence items; the console's coverage metadata records truncation. No claim is made to retrieve an unlimited corpus in one request.

Version 23 uses the same speaker model for French and English; selecting an ASR locale does not enroll or verify a different identity. An anonymous matched guest can receive a fresh native owner comparison on clean speech with at least three useful seconds, at most three attempts per SID with a twelve-second cooldown in this call. Short, mixed, replayed or conflicting declared-guest samples cannot bypass those checks. This needs no new model download and does not create persistent guest profiles.

### Provider recovery and speaker handoff

`LUMA_ATTEMPT_DEADLINE=3.5` bounds each of at most two generation attempts. The second uses plain spoken text to avoid repeating a broken JSON-format response. Only complete text actually received is retained after a partial failure; provider availability is not guaranteed. `test_stream_resilience.py` injects blank JSON, malformed/truncated replies, disconnects, invalid credentials and cancellation. `test_interlocuteurs.py` covers named guests, owner return, temporary-guest return, short-take accumulation and private-memory isolation.

On the phone, let the original speaker be verified, have another consenting speaker answer, then return without saying the original name. Also test a call initially answered by the guest. The current-speaker panel and per-turn provider diagnostics show what actually happened. Call participants not enrolled in Basira retain temporary contexts only for that call.

When a stable anonymous voice is ready, Luma may ask “What should I call you?” or “Comment souhaitez-vous que je vous appelle ?”, including during the current subject. A fully played question is asked only once; one unheard retry is allowed after twelve seconds. English replies such as “My name is Alice” label that temporary voice but never prove owner identity. Sample diagnostics show language, useful speech and embedding availability so an ASR failure can be distinguished from a speaker comparison failure.


## Experimental two-voice overlap

This opt-in path processes at most two simultaneous voices. Version 17 schedules rolling windows during incoming audio and ingests long speech in eight-second chunks; each separator input still has a 12-second limit. It does not connect to Teams and is not a causal streaming separator. Detected mixed/separated speech uses shared call context only; it cannot enroll or authorize personal memory.

Install the pinned models explicitly (about 26 MB). No microphone or conversation is uploaded:

```sh
python3 installer_chevauchement.py --download
python3 installer_chevauchement.py --verify
```

The installer targets `~/Library/Application Support/SAWM/Appel local/overlap`. It preserves both pinned model cards and a notice with upstream credits/license declarations. The separator card declares CC-BY-SA-4.0; its upstream card has a CC-BY-SA-3.0/4.0 discrepancy recorded in that notice. Review those source terms for distribution. Detection uses the MIT-declared Pyannote export.

Reuse the local voice environment installed earlier, which includes ONNX Runtime 1.32.0 and NumPy. Save the following local configuration as `~/.config/sawm/luma-overlap.json` with mode 0600. Adjust paths if your environment differs; Python must have compatible NumPy and ONNX Runtime available.

```json
{
  "enabled": true,
  "model_dir": "~/Library/Application Support/SAWM/Appel local/overlap",
  "python": "~/Library/Application Support/SAWM/Appel local-voix/env/bin/python",
  "runtime": "~/Library/Application Support/SAWM/Appel local-voix/env/lib/python3.11/site-packages"
}
```

Restart Luma after changing this file. `enabled: false` disables the path on restart. The main API environment does not import ONNX Runtime. The console shows activation, provisional tracks and measured model-compute time; this metric excludes speech capture, final transcription, model reply and voice playback. Similar voices, room acoustics, quiet participants or more than two voices can still yield an uncertain result. Test with your intended microphones before relying on meeting attribution.

### Shared call memory

Add `"call_memory": true` to the same private configuration to enable asynchronous conversation-scoped Cloud Basira storage, using the existing official SDK credentials. Without this option, per-speaker threads remain local and temporary. No audio, voice vector or raw owner profile is written by this adapter. Finalized heard words and actually played assistant sentences enter its bounded outbox and durable local projection. Unknown/candidate metadata is preserved; signed append-only v2 corrections update attribution without replacing the quote. Logical speaker/topic partitions stay inside the conversation `monde`. Local persistence, accepted jobs and confirmed Cloud jobs are reported separately. Recall evidence must validate its scope, integrity and signed attribution; it never authorizes personal memory.

After fresh owner verification, v22 can persist a hashed, authenticated profile-to-conversation binding. `local_person_context` can immediately select quotes from up to eight active bound conversations while native recall runs in the background. Restarted services can use those new bindings after fresh proof; pre-v22 or otherwise unbound conversations are not automatically associated. Asking what another person said selects only shared bound-call quotes, never their private memory entity. The existing personal journal is retained.

The call registry, text outbox, projection and hashed profile bindings live under `~/Library/Application Support/SAWM/Appel local/call-memory`, with private permissions. Access expires after 48 hours; this is **not remote deletion**. Explicit forget removes the local projection/bindings, requests only the registered call entities and reports unconfirmed deletion if the API key lacks `memory:purge`. It never expands key grants or purges an entire space. The earlier test key confirmed writes/recall but denied this entity purge; do not describe those test events as remotely deleted. A production account needs an agreed retention policy and a suitable entity-scoped purge grant.

### Conversation continuity and language

Version 21 supervision shows an adaptive listening mode: discovering, one stable voice, a possible change, or multiple voices heard. These are soft voice observations, not a physical headcount or independent-sample guarantee. Raw overlap detection remains active; stable speech avoids unnecessary guest-reference collection and remote identity checks. Personal recall may start after a clean current owner preview, but private model context requires full current-turn verification. Ordinary same-topic follow-ups reuse a bounded 60-second cache, including explicit same-dossier references with a matching topic. Dated history and a different named topic retain separate routing. New audio closes the private-response proof; uncertainty seals the cache for a later fresh owner match. Completed clean long chunks can establish their own full-sample owner proof; separated audio cannot.

The v21 weak-sentinel continuity hold needs no new model download: one clean observation up to 1.4 seconds may retain an established soft focus for two seconds, with all-voice comparison and no private authority. Replays cannot extend it; raw uncertainty/overlap, handoff, change or ambiguity cancels it. A fuller retry uses only the same take. Owner variants require complete verified clean speech with at least two useful seconds, an unchanged canonical score of at least 0.70 and the existing 0.06 competitor margin; only three auxiliary references are retained. The hold and learned variants are temporary call state, not persistent guest enrollment or a lower authentication threshold.

Version 24 adds a separate retained conversation name. A recognized owner/named guest can remain displayed during repeated clean weak English/short speech and long pauses, with a pending-confirmation indicator. This does not reuse private voice proof. Raw uncertainty keeps the last name but pauses association; a handoff, conflicting identity, overlap or reliable new voice suspends it. The older two-second processing hint above and this call-long conversational focus serve different purposes. No new model or configuration is required.

Coherent pending-owner snippets may build a background verification sample: at least 700 useful milliseconds each, 0.66 similarity to both the first and recent snippet, three useful seconds in total, a twenty-second lifetime and at most six clips/twelve seconds. Its native result can improve a future reference only, with call/profile/focus guards. It never authorizes the current reply or rewrites earlier transcript/journal attribution. Inspect pending/confirmed focus, sample diagnostics and the current-turn proof separately when testing a language change; similarity indices are not probabilities.

Use the local cut/callback control to continue one conversation. Finalized shared quotes, provisional attribution and the chosen language carry into the callback; a fresh call ID and fresh speaker/private-memory verification remain mandatory. The same shared entity receives new events without duplicating historical quotes. Ending the conversation clears the pending callback. The pending callback itself is RAM-only; durable v22 bound-call history is a separate lookup available after a restart and fresh owner proof. Stored Cloud events, locally durable quotes and the model's active context are distinct.

The topic index holds at most eight topics and 200 events. It uses literal quoted identifiers, date/continuation cues and evidenced closure/reopening as advisory routing. A language-only request retains the active subject without a new memory read; a mixed business/language request keeps its business clause. An explicit completion or farewell stops a redundant reread. These rules do not guarantee that every microphone sound has a correct transcription or speaker label.

French and English are supported through installed Apple speech assets, without a model download during calls. The file/stream helpers accept `--locale fr-FR` or `--locale en-US`; `transcrire --list-locales` reports installed assets and `transcrire --locale en-US --probe` verifies the requested engine. On the qualified Mac, French uses SpeechTranscriber and English uses the installed DictationTranscriber. Rebuild both ignored helper binaries after changing their Swift sources. Cartesia receives the selected language; its warm hesitation cache is partitioned by language. The local Kokoro fallback remains a French voice and is not qualified for English pronunciation.
