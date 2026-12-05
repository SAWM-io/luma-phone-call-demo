# Luma real-time architecture · version 7

## Data flow

```mermaid
flowchart LR
  Mic[Microphone + echo reference] --> VAD[AudioWorklet + adaptive VAD]
  VAD --> WS[Local WebSocket PCM]
  WS --> STT[Apple streaming STT]
  WS --> Speaker[Anticipatory speaker verification]
  STT --> Router[Call / turn / speaker epoch]
  Speaker --> Gate[Private-context gate]
  Router --> L1[Live context]
  Router --> L2[Basira evidence recall]
  Router --> Web[Public search]
  Router --> Docs[Authorized documents]
  Router --> Business[Read-only catalogue]
  Gate --> L2
  L1 --> Model[DeepSeek Flash SSE]
  L2 --> Model
  Web --> Model
  Docs --> Model
  Business --> Model
  Model --> Parser[Incremental spoken JSON field]
  Parser --> TTS[Warm Kokoro + prefetch]
  TTS --> Audio[Scheduled AudioContext buffers]
  VAD --> Cancel[Cancel obsolete turn + queued audio]
  Model --> Queue[Private SQLite durable outbox]
  Queue --> Basira[Official Basira SDK]
  Basira --> Receipt[Confirm receipt before opinion projection]
```

## Existing components retained

The local ring/answer/callback flow, microphone permissions and recovery, Apple offline file-STT fallback, warm Kokoro process, six prosody styles, echo cancellation, Basira voice enrolment/deletion, SDK pin, evidence validator and durable opinion projection were retained. This is an incremental update rather than a replacement application.

## Concurrency and deadlines

`temps_reel.py` supplies turn-local event contexts, routing and bounded metrics. `serveur.py` owns one active call. Each utterance has its own ID; a speaker epoch invalidates prior private state. Audio input, speculative speaker checks, memory prefetch and independent research can overlap. A slow research branch has a separate deadline. The dialogue lock prevents two completed utterances from modifying the same call simultaneously; it does not stop audio capture or barge-in.

`audio_flux.py` frames PCM into `transcrire_flux`, compiled from `transcrire_flux.swift`. French SpeechAnalyzer emits volatile results before the utterance ends. The final transcript is reused by the HTTP streaming dialogue; file transcription remains a real fallback. Audio is bounded to 22 seconds per socket, sockets to 25 seconds, and partial-result futures to five per call.

The response transport is SSE. Context variables attach provider events to the right turn, including child tasks. HTTP streaming cancellation and `/api/interrupt` cancel old work. Explicit synthesis task registration prevents an interrupted phrase from remaining in the active TTS queue. Capture continues while synthesized speech plays.

Read-only Basira calls use an atomic profile snapshot and validate its binding again after the network response. They do not acquire the Cloud-write mutation lock. A shared HTTPX connection pool is passed through the documented SDK constructor. Mutations remain serialized and idempotent. Foreground recall never waits for the outbox to drain.

## Identity boundaries

STT recognizes words. Voice verification compares a sample to the one enrolled profile. A declarative identity can contradict the expected contact but never unlocks it. This release does not provide general multi-speaker diarization or a directory of independently enrolled users. A guest remains temporary and is not merged into the owner's history. Pre-verification turns are not retroactively imported into the owner journal.

A usable sample needs approximately three seconds of voiced audio. During longer incoming turns, verification can start before speech ends. Its result is held until the transcript and call/profile binding have been checked. Short or unavailable checks close the private-context gate for that turn. Spoken replay attacks and overlapping speakers remain limitations: this is conversational routing, not authentication. Sensitive transactions are not exposed.

## Memory and temporal evidence

The checked official SDK is Basira 1.2.1, SHA-256 `2a49eb7c2af6a4e47ff29ba22a7f1bc48364f389209f1b983a02cce5bef30162`. The downloaded official SDK matched this file during validation.

Native `voice_enroll`, `voice_identify`, `voice_forget`, `remember_turn`, `job`, `recall_tsst` and `flashback` are used. Both documented evidence schemas are accepted: `basira-evidence/v1` and `basira-tsst-evidence/v1`. Scope, evidence identifier and `integrity_verified` must pass before any excerpt reaches generation. The SDK itself is unchanged.

L2 uses TSST by default, with a bounded targeted request and ten evidence rows at most. `LUMA_RECALL_MODE=classic` selects the previously qualified classic recall. L3 recognizes explicit ISO dates in phrases such as `Que savait-on au 2026-12-04 ?` and calls the SDK Flashback method with a knowledge-time cutoff in the configured timezone. An unavailable historical projection is never replaced with today's evidence presented as historical. Vague dates are not silently resolved to a fabricated timestamp.

Current utterances can correct older claims. Luma's evidence-linked interpretations preserve revision checks and contradiction references. They are separate from proven caller facts. This release does not call native ODVL ranking or SAWM Cloud response APIs; it does not relabel its DeepSeek-generated interpretations as a native ODVL state.

## Storage and consent

Original owner state is preserved. The local journal and profile are private, with a backup made before upgrading. Raw input audio is ephemeral; file-STT temporary WAVs are deleted. Only consented enrolment/verification samples are sent to Basira. Text plus the permitted context reaches DeepSeek. Public search receives the user's public query, without appended private memory. API credentials never reach the browser or telemetry.

The SQLite outbox survives restarts. A receipt accepted by the service is distinct from a completed job. An unconfirmed proposal is never projected as an established opinion. Removing the voiceprint also clears the local journal and its association. Basira text history has its own retention lifecycle and is not falsely described as erased by voiceprint deletion.

Supervision buffers are bounded in RAM. Text events are filtered to the active call and speaker epoch, so a new caller does not receive the previous person's technical transcript or evidence. Aggregate timings and write counts remain operational statistics.

## Main changed files

- `serveur.py`: streaming routes, speaker checks, privacy gates, asynchronous recalls, outbox confirmation, scoped supervision and cancellation.
- `modele.py`: persistent async provider client, real SSE generation, open dialogue, grounded research context and configurable deadlines.
- `memoire.py`: nonblocking read snapshots, shared transport, native TSST/Flashback, strict evidence integrity and detailed voice verdicts.
- `app.js`, `index.html`, `style.css`: partial transcription, response prefetch and scheduled playback, interruption metrics and the live console in the SAWM design.
- `temps_reel.py`, `audio_flux.py`, `transcrire_flux.swift`, `recherche.py`: orchestration primitives, local streaming STT and read-only specialists.
- `lancer.py`, launcher scripts, setup files: version-aware deployment and standalone setup.
- `test_temps_reel.py`, `test_memoire.py`, `test_serveur.py`, `tests_ui/parcours.cjs`: acceptance and regression coverage.
