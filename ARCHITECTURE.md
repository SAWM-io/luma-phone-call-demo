# Luma real-time architecture · version 24

## Retained focus and exact voice proof

`SpeakerFocus` retains a previously recognized owner/named guest for the current physical call independently of this take's private authorization. Repeated clean weak, missing or ambiguous observations keep that label with `confirmation_pending=true`; elapsed silence or the ASR language does not by itself clear it. Shared words may receive a provisional `continuity_pending` association, never a verified attribution. Raw uncertainty/unavailability keeps the last name but pauses association. Handoff, contradictory self-identification, raw overlap or reliable different-voice evidence clears the active focus. Every snapshot explicitly has `private_authorized=false` and carries a monotonic revision so stale UI updates cannot replace newer state.

Display switching uses hysteresis: a different known candidate must reach 0.80 and beat the retained reference by 0.10, with at least 700 useful milliseconds in the complete take. A strong anti-focus score of 0.20 or below is considered only on a complete take with at least two useful seconds. These are uncalibrated cosines, not identity probabilities. The owner classifier's existing 0.70 threshold and 0.06 all-competitor margin remain separate and unchanged. A short preview at 0.38 or below suspends speculative private preview and records suspicion; irreversible WebSocket take-level change needs a fuller score at or below 0.20 over at least two useful seconds, or a reliably separated known challenger with at least 700 useful milliseconds. Weak owner observations do not create or teach phantom guests.

`FocusVoiceWindow` can join consecutive clean pending-owner takes as a candidate for background native verification. Each clip needs at least 700 useful milliseconds and cosine 0.66 against both the first fixed vector and most recent vector; no absolute owner-match floor is used to construct this candidate. Unique audio digests prevent replay credit. Bounds are six clips, twelve seconds/384,000 PCM bytes and a twenty-second lifetime from the first accepted clip. At least three useful seconds and 96,000 bytes are required before emission; incompatibility, invalid input or a barrier discards the window. Only bounded RAM audio/vectors are held, and call/profile/focus changes clear them.

An emitted aggregate uses a synthetic validation turn ID, separate from actual heard turns. Native receipt handling checks the call, profile and focus-generation guard after awaits; a handoff, uncertainty barrier or reset invalidates late work. A valid receipt may add a future comparison variant but cannot restore the current identity/private prompt, retroactively verify a constituent utterance, relabel its quote or import it into the personal journal. The next complete capture must still pass ordinary verification. Original-audio guards and exact current-turn proof remain authoritative.

## Bilingual continuity and temporary names

Transcription language is not a speaker-matching input. The pinned local WeSpeaker extractor receives mono PCM16 at 16 kHz, with at least 700 ms of useful speech. Owner classification retains the 0.70 cosine floor and 0.06 all-competitor margin; a weak short sentinel can retry fuller audio from that same clean take. Native `voice_identify` receives audio, the enrolled entity and the wideband channel, without a language/name proof. Local cosine success does not establish native cross-language behavior.

`NativeRechecks` allows fresh comparison for an eligible anonymous temporary voice even when it already matches its guest reference. This prevents the guest-cost optimization from indefinitely blocking owner recovery. Eligibility still requires clean original audio, no conflicting declared guest and at least three useful seconds. The call-local limiter allows at most three attempts per stable SID, twelve seconds apart, for at most eight voices; replayed audio cannot consume a new attempt under another SID. A reservation is permission to compare, not a result or private authorization. Native results retain exact audio, call, profile and freshness checks.

`SpeakerNaming` is a separate bounded ask-once helper. Only a ready unnamed stable guest SID can reserve the short French/English question, including during an existing topic. A complete matching played sentence marks it heard; cancelled, partial or failed output does not. One unheard retry may occur after the fixed initial twelve-second deadline, with at most two attempts and no replay extension. Naming state is cleared with the call. English live self-introductions and a compatible short reply can label that followed guest; a declared name never verifies the owner, merges journals or opens private recall. Quoted/reported introductions and ordinary adjectives are not self-identification.

## Shared conversation memory and routing

`FilAppel` records accepted finalized user words and playback-acknowledged assistant speech. Unknown, candidate, declared and verified attribution remain distinct; not detecting another voice is not owner proof. A v2 signed append-only attribution event references the immutable original quote. Its validated latest revision updates the local projection, speaker threads and callback metadata without rewriting what was heard, creating a persistent guest voice profile or authorizing private recall.

`memoire_appel.py` stores these quoted events and their durable local projection in private SQLite state. Logical speaker/topic partitions live inside one conversation `monde`, using documented native event, receipt and entity-scoped recall operations. There is no fabricated native speaker-update API. Local context reads require no SDK, network or database query; background native reads refresh validated evidence. Local durability, queued/accepted work and Cloud confirmation are separate states.

Only fresh verified owner proof may create a SHA-256 profile binding authenticated with the conversation's HMAC secret. Relevant history can then be read from at most eight active bound conversations, including after a restart; older unbound scopes are not inferred from a name, phone number or voice candidate. An explicit request about another participant may include shared quotes from these bound conversations, never that person's private entity. The original personal journal and its authorization gate remain separate.

`DossiersAppel` indexes at most eight topics and 200 heard/played events. Dynamic names, identifiers and lexical cues select current, closed or dated evidence; exact native query matches can supply semantic synonyms but cannot override a conflicting place or invoice identifier. Status changes require literal user closure/reopening evidence and remain heuristic. Attribution revisions update provenance without counting or closing the event twice. Closure/farewell responses bypass redundant generation and recall.

The pre-call default (French or the callback's retained language), explicit French/English selection and live language requests set conversation language independently of speaker identity. A pure language-control quote stays in the shared ledger without changing the active topic, terms or status and without launching recall. Mixed language/business requests retain the business clause. Old evidence, quoted text and reported or negated requests cannot steer the language. ASR, model and Cartesia receive the same task-local preference.

## Data flow

The adaptive monitor is a bounded cost planner, not an identity authority. In a stable single-voice state, original audio still passes the overlap detector, then a short same-active sentinel checks for change. The final private decision always compares known competitors. Positive overlap, a different voice or an explicit handoff invalidates speculative private previews. A confirmed overlap earlier in a take cannot be erased by a later clean tail.

Monitor modes are `discovering`, `single`, `switching` and `multiple`. Counts describe observed voice hypotheses, not people physically present. WebSocket and final observations of one take can both contribute to this soft stability estimate; its observation count is not evidence of independent recordings. It cannot grant private access or replace the final comparison. The separate fragment bank deduplicates original-time speech coverage before accumulating temporary references.

For an already established focus, one clean inconclusive observation of at most 1,400 ms may retain its label for a two-second continuity hold. During the hold, `compare_all` remains true and `private_authorized` remains false. Replayed observations cannot extend or repair the hold; expiry or a second inconclusive observation suspends it. Raw uncertainty/overlap, an announced handoff, a different voice or competing ambiguous matches cancel it. A fresh adequate match is required to recover ordinary continuity.

The short sentinel may retry with fuller useful speech from its own original take only when there is no definite change or ambiguous competitor and that take has no overlap/handoff/change history. No earlier speaker's audio is prepended. This retry is separate from owner-reference learning: only complete verified original clean owner speech with at least 2,000 ms of useful audio can add a variant. The native canonical stays immutable; a variant must independently meet its 0.70 floor and win the all-competitor comparison with the 0.06 margin. Storage is bounded to that canonical plus three auxiliary references. Weak chains, grace holds, declared guests, handoffs and overlap cannot teach it.

Owner personal recall runs concurrently with incoming ASR only after a clean owner preview tied to the current call, profile and voice epoch. The cache is bounded by topic, profile, epoch and time and rechecks its space binding; an unknown turn sees only shared context. A completed clean long capture can establish its own native/local proof. Its later response revalidates the captured profile, epoch, heard revision and audio revision before model invocation and after awaits. Starting new WebSocket audio suspends proof and invalidates private response-cache replay. A validated newer local attribution revision supersedes an older native original. Historical queries use dated native recall, while ordinary continuations use targeted quick reads or the retained cache.

The cache holds at most eight entries with a 60-second lifetime. A handoff or uncertain take seals usable owner context without exposing it in a guest prompt; a fresh matching owner sample can restore that context. Same-dossier follow-ups require an actual recent topic anchor, not merely words such as “amount” or “condition”. Explicit past/date markers and topic changes take precedence. Quick-query preparation excludes recall-control wording so an ordinary continuation does not silently select the historical/deep route.

`/api/listen` ingests bounded speech without invoking Flash. Clean speech proven to be the owner can populate the personal journal and start scoped recall; separated or unassigned speech remains shared and unverified. `/api/respond` uses the latest still-valid capture proof for an owner response, otherwise shared context. It uses actual captured words rather than inserting a fictional user instruction into the private journal. A cached receipt for old owner audio cannot reauthorize a newer guest turn; a new WebSocket take also invalidates current response authority.

```mermaid
flowchart LR
  Mic[Microphone + echo reference] --> VAD[AudioWorklet + adaptive VAD]
  VAD --> WS[Local WebSocket PCM]
  WS --> STT[Apple streaming STT]
  WS --> Speaker[Anticipatory speaker verification]
  WS --> Windows[Rolling original-audio windows]
  Windows --> Separate[Guarded two-voice separation]
  Separate --> Bank[Coherent call-local voice fragments]
  Bank --> Threads[Bounded per-speaker quoted threads]
  VAD --> Ingest[Eight-second continuous ingestion]
  Ingest --> Threads
  Threads --> Model
  Threads --> SharedQueue[Heard / played call outbox]
  SharedQueue --> SharedBasira[Separate Basira call entity]
  SharedBasira --> SharedProof[Validated background shared recall]
  SharedProof --> Model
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
  Parser --> TTS[Cartesia PCM / optional Kokoro WAV]
  TTS --> Audio[Scheduled AudioContext buffers]
  VAD --> Cancel[Cancel obsolete turn + queued audio]
  Model --> Queue[Private SQLite durable outbox]
  Queue --> Basira[Official Basira SDK]
  Basira --> Receipt[Confirm receipt before opinion projection]
```

The fragment bank never grants private-memory access. It accumulates unique voiced intervals, keeps a fixed canonical vector for learning and abstains on ambiguous matches. Coherent auxiliary references may classify a later fragment without learning from it when canonical similarity is weaker. Names require an exact declaration from that provisional track. A similarity to the owner cannot erase a competing guest reference. Temporary voice references are cleared at every hangup; finalized shared quotes may remain in the configured durable conversation memory.

Each physical call has a fresh call ID and speaker state. An explicit local callback may continue the original conversation ID, rehydrating finalized shared heard/played quotes, their provisional metadata and language in a bounded new thread. Old segment tokens and private snapshots are never reused. New shared events use that same Basira entity with increasing sequence values; replayed historical quotes are not enqueued again. A restart clears the in-memory pending callback, while durable v22 profile-bound quotes remain searchable only after fresh proof.

The call language is separate from identity and historical evidence. Pre-call selection or current live language requests select French/English; automatic mode may use an initial unambiguous greeting. The model prompt, file/partial Apple ASR and Cartesia tasks receive the same task-local language value; web pages and old quotations cannot change it. English uses the installed DictationTranscriber when SpeechTranscriber has no English asset. Resampled streaming input is timestamped using the cumulative converted frame count to avoid overlap at sample boundaries.

Incoming analysis has one active background scan per call. Finalized long-speech chunks are ingested without invoking the language model; replies wait for prior ingestions. Local per-speaker threads are immediate. Optional native shared-call writes and recalls run separately, with bounded queues and actual confirmation counts; a cold recall does not block the first answer. Cloud access expiry and remote deletion are distinct, and explicit purge failures remain visible. This path supports two voices on one local microphone; it provides no Teams connector or multi-source meeting capture.

Positive overlap never authorizes raw mixed ASR as owner speech. When analysis is uncertain but reports zero overlap, sufficient speech and no earlier positive overlap in that take, intelligible words may enter only the unassigned shared thread. This keeps useful dialogue without turning uncertainty into owner proof. Unavailable or unusable audio asks naturally for repetition; technical reasons stay in supervision.

## Existing components retained

The local ring/answer/callback flow, microphone permissions and recovery, Apple offline file-STT fallback, warm Kokoro process, six prosody styles, echo cancellation, Basira voice enrolment/deletion, SDK pin, evidence validator and durable opinion projection were retained. This is an incremental update rather than a replacement application.

## Concurrency and deadlines

`temps_reel.py` supplies turn-local event contexts, routing and bounded metrics. `serveur.py` owns one active call. Each utterance has its own ID; a speaker epoch invalidates prior private state. Audio input, speculative speaker checks, memory prefetch and independent research can overlap. A slow research branch has a separate deadline. The dialogue lock prevents two completed utterances from modifying the same call simultaneously; it does not stop audio capture or barge-in.

`audio_flux.py` frames PCM into `transcrire_flux`, compiled from `transcrire_flux.swift`. Installed Apple engines emit volatile results before the utterance ends. The final transcript is reused by the HTTP streaming dialogue; file transcription remains a real fallback. Socket duration and accumulated PCM are bounded to 25 seconds, with five retained partial-result futures per call. Browser ingestion normally cuts continuous speech at eight seconds; a separator input is limited to 12 seconds without truncation.

The response transport is SSE. Context variables attach provider events to the right turn, including child tasks. HTTP streaming cancellation and `/api/interrupt` cancel old work. Explicit synthesis task registration prevents an interrupted phrase from remaining in the active TTS queue. Capture continues while synthesized speech plays.

Read-only Basira calls use an atomic profile snapshot and validate its binding again after the network response. They do not acquire the Cloud-write mutation lock. A shared HTTPX connection pool is passed through the documented SDK constructor. Mutations remain serialized and idempotent. Foreground recall never waits for the outbox to drain.

## Identity boundaries

STT recognizes words. Voice verification compares a sample to the one enrolled profile. A declarative identity can contradict the expected contact but never unlocks it. This release does not provide general multi-speaker diarization or a directory of independently enrolled users. A guest remains temporary and is not merged into the owner's history. Pre-verification turns are not retroactively imported into the owner journal.

A usable sample needs approximately three seconds of voiced audio. During longer incoming turns, verification can start before speech ends. Its result is held until the transcript and call/profile binding have been checked. Short samples can use a same-call ephemeral anchor only after the first Basira verification. The local matcher abstains on ambiguous or inadequate speech; an unavailable runtime retains the closed gate. This is measured continuity, not trust in a name, phone number or elapsed time. Spoken replay attacks and overlapping speakers remain limitations: this is conversational routing, not authentication. Sensitive transactions are not exposed.

## Memory and temporal evidence

The checked official SDK is Basira 1.2.1, SHA-256 `2a49eb7c2af6a4e47ff29ba22a7f1bc48364f389209f1b983a02cce5bef30162`. The downloaded official SDK matched this file during validation.

Native `voice_enroll`, `voice_identify`, `voice_forget`, `remember_turn`, `job`, `recall_tsst` and `flashback` are used. Both documented evidence schemas are accepted: `basira-evidence/v1` and `basira-tsst-evidence/v1`. Scope, evidence identifier and `integrity_verified` must pass before any excerpt reaches generation. The SDK itself is unchanged.

L2 uses TSST by default, with a bounded targeted request and ten evidence rows at most. `LUMA_RECALL_MODE=classic` selects the previously qualified classic recall. L3 recognizes explicit ISO dates in phrases such as `Que savait-on au 2026-12-04 ?` and calls the SDK Flashback method with a knowledge-time cutoff in the configured timezone. An unavailable historical projection is never replaced with today's evidence presented as historical. Vague dates are not silently resolved to a fabricated timestamp.

Current utterances can correct older claims. Luma's evidence-linked interpretations preserve revision checks and contradiction references. They are separate from proven caller facts. This release does not call native ODVL ranking or SAWM Cloud response APIs; it does not relabel its DeepSeek-generated interpretations as a native ODVL state.

## Storage and consent

Original owner state is preserved. The local journal and profile are private, with a backup made before upgrading. Raw input audio is ephemeral; file-STT temporary WAVs are deleted. Only consented enrolment/verification samples are sent to Basira. Text plus the permitted context reaches DeepSeek. Public search receives the user's public query, without appended private memory. API credentials never reach the browser or telemetry.

The SQLite outbox survives restarts. A receipt accepted by the service is distinct from a completed job. An unconfirmed proposal is never projected as an established opinion. Removing the voiceprint also clears the local journal and its association. Basira text history has its own retention lifecycle and is not falsely described as erased by voiceprint deletion.

Shared-call access expires after 48 hours without implying remote deletion. Explicit forgetting removes the local conversation projection and profile bindings and attempts the registered entity purge. A rejected or unconfirmed remote purge stays visible; the existing test key's `403 scope_denied` is not a deletion receipt. No key grant or whole-space purge is attempted.

Supervision buffers are bounded in RAM. Text events are filtered to the active call and speaker epoch, so a new caller does not receive the previous person's technical transcript or evidence. Aggregate timings and write counts remain operational statistics.

## Main changed files

- `serveur.py`: streaming routes, speaker checks, privacy gates, asynchronous recalls, outbox confirmation, scoped supervision and cancellation.
- `modele.py`: persistent async provider client, real SSE generation, open dialogue, grounded research context and configurable deadlines.
- `memoire.py`: nonblocking read snapshots, shared transport, native TSST/Flashback, strict evidence integrity and detailed voice verdicts.
- `memoire_appel.py`, `contexte_appel.py`, `dossiers_appel.py`: signed shared quotes/corrections, durable projections and profile bindings, attributed live threads and bounded topic hints.
- `speaker_naming.py`, `speaker_recheck.py`, `identite.py`: playback-aware temporary names, bounded anonymous native retries and French/English declaration parsing.
- `speaker_focus.py`, `focus_voice_window.py`: retained conversational labels and bounded coherent candidate audio, separate from private authorization.
- `app.js`, `index.html`, `style.css`: partial transcription, response prefetch and scheduled playback, interruption metrics and the live console in the SAWM design.
- `temps_reel.py`, `audio_flux.py`, `transcrire_flux.swift`, `recherche.py`: orchestration primitives, local streaming STT and read-only specialists.
- `lancer.py`, launcher scripts, setup files: version-aware deployment and standalone setup.
- `test_temps_reel.py`, `test_memoire.py`, `test_serveur.py`, `tests_ui/parcours.cjs`: acceptance and regression coverage.

## Historical component notes

The versioned sections below record earlier behavior and measurements. Current v24 scope, overlap handling, thresholds and cache/proof rules above take precedence over superseded implementation descriptions.

## Version 8 additions

`continuite_vocale.py` runs the pinned WeSpeaker extractor in a warm local process. A remote-verified sample establishes an in-memory anchor; follow-ups need at least 700 ms of useful speech. A cosine score of at least 0.70 permits continuity, at most 0.38 rejects it, and intermediate scores abstain. These are engineering thresholds validated on synthetic fixtures, not a population-wide false-acceptance guarantee. Overlapping speakers and replay remain unsupported. The worker clears its last input references after each request and is killed on forgetting.

Historical routing recognizes French recall variants and cancels an unrelated prefetch whether it is running or finished. Native `recall_deep(depth=320)` validates every returned evidence row before selecting a compact topic-relevant context. A generic callback uses a separate resume plan to avoid filtering out the previous subject by the words of a greeting. A zero-match named subject is reported as missing, rather than replaced by unrelated memories.

`Journal.recall_local` searches up to 2,000 saved turns within the exact verified profile. Local dialogue has distinct provenance and includes accepted but not yet Cloud-confirmed words. Cancelled or failed answers no longer discard the verified user's utterance: the writer can call the documented SDK `remember` method for a user-only message. Existing native event IDs make retrying the same event idempotent. Legacy accepted records can recover their original receipts by replaying the same identifiers.

## Version 9 speaker scopes and Flash recovery

`interlocuteurs.py` maintains per-call worlds: the registered owner opens `person/private`; each unregistered voice opens its own `call/speaker/temporary` world; a separate call-level topic list carries only public product topics. Returning to a speaker restores the corresponding temporary history or registered-owner journal. Switching epochs invalidates selected private context and prefetches while retaining other speakers' in-memory references for this call. No global space-wide memory is exposed to an unknown voice.

Local observations start alongside STT and can publish provisional hypotheses every half-second of audio. The final routing decision waits for the transcript and a usable sample. Temporary voices use up to three confidently associated references, a 0.70 match threshold and a 0.06 separation margin. This avoids treating a phonetic variation as a new person merely because it differs from the first sample. Unknown-world audio is accumulated separately; a native match can restore the owner after several short utterances. No audio from two distinct voice worlds is concatenated.

Current speaker metadata is supplied to generation independently of historical utterances. A previous guest saying “I am ChatGPT” cannot override the next turn's verified owner. A declared name is labelled as declared. The supervision panel shows the actual active speaker and temporary/persistent scope.

`modele.py` distinguishes authentication, HTTP, network, timeout, blank JSON, invalid JSON and truncated JSON. DeepSeek documents that JSON-mode non-JSON output can be replaced with spaces: [official JSON Output documentation](https://api-docs.deepseek.com/guides/json_mode/). The structured attempt is bounded by `LUMA_ATTEMPT_DEADLINE` (3.5 seconds by default); at most one plain-speech attempt follows when no speech has been emitted. Authentication failures and user cancellation are not retried. Complete speech survives a truncated optional opinion annex; incomplete trailing words are discarded, not invented. Diagnostic events/logs include counts, finish reason and failure category, never provider body text, keys or chain-of-thought.

The local demo currently has one enrolled persistent owner. Other participants have distinct temporary contexts inside the call. Persistent multi-person enrolment, group authentication, overlapping-speaker separation and liveness are not claimed.
## Version 10: Cartesia audio transport

With a configured server-side Cartesia key, `voix_cartesia.py` reuses one HTTPX pool and streams raw 24 kHz mono PCM16 from `/tts/bytes`. The API version and selected voice/model are configurable. `/api/say/stream` forwards bounded length-prefixed PCM frames through an eight-frame queue, with distinct end/error markers. The first upstream chunk is required before HTTP success; later failures cannot masquerade as a complete utterance. `/api/say` retains WAV compatibility.

`prepareVoice` starts each sentence request immediately; `voiceChunks` handles split frame headers and samples, and `playVoice` schedules Web Audio buffers continuously with an initial 80 ms reserve. All output still passes through the existing echo-reference bus. The same turn ID owns generation, audio fetch and provider tasks, so interruption and hangup close them together. Cancellation also explicitly closes an upstream generator blocked by backpressure. No provider retry occurs after the first audio has been emitted, preventing repeated speech.

The one-owner Basira verification, temporary guest worlds and memory-scope boundaries are unchanged. Only the response text is sent to Cartesia. French tone uses wording and modest speed guidance; English-only emotion controls are not claimed for French.

## Version 11: handoff continuity

Rolling speaker previews are provisional and may cover only a phonetic fragment. The finalized turn now computes its own embedding from the complete useful speech, alongside final transcription. Existing confidence thresholds and guest-world separation remain unchanged. A weak/unmatched sample does not inherit another guest's temporary history.

A call-level introduction flag prevents uncertain world changes from replaying the scripted owner/guest greeting. A name question is armed only when actually asked, and a matched guest keeps the declared name. “Chat GPT” is parsed as one declared label, never as proof of owner identity. Model context distinguishes a temporary guest from a genuinely new introduction and directs the agent to continue the current subject after a handoff. Shared renewal context is only a generic topic label; private account details and historical owner evidence remain excluded.
## Version 12: scored speaker tracking and native receipt lineage

Every rolling observation compares the current audio against all within-call references through `suivi_voix.py`, independently of transcription and generation. Previews run at most once per 500 ms of incoming audio when the worker is available. The final utterance still receives its own full-speech comparison. A local assignment requires a cosine score of at least 0.70 and a separation margin of at least 0.06; ambiguous observations abstain. The UI displays clamped 0–100 similarity indices, candidate scores, provisional status and pending native checks. These are not calibrated probabilities or liveness/authentication claims.

The original owner reference is retained alongside up to three additional native-verified references. Native comparisons are bound to profile, turn and an exact audio digest, with at most two pending checks. A late successful native receipt can add a reference only while the same call/profile remains valid; it never exposes memories to the current speaker by itself. A temporary owner alias can be marked only from exact audio that received a native confirmation. Alias histories are never merged into the owner's journal. Name conflicts remain closed for uninterrupted same-voice roleplay, but a confidently different intervening voice permits a verified owner return. Common acknowledgements such as “OK” cannot establish a declared identity.

Interrupting a pending comparison discards its routing task and frozen sample. Its native receipt may still improve later references, while the next utterance needs its own evidence. A streaming prefetch with a different audio digest cannot authorize final audio. All references, native-task associations and speaker histories are cleared at hangup or forgetting; none are persisted as new guest profiles.
## Version 13: one spoken thread, separate personal evidence

`FilAppel` is a bounded RAM ledger independent of per-person history: 48 events, 12,000 shared characters and 16 events per generation window. Final user speech is appended with speaker ID, declared/verified label and turn before generation, so a failed or cancelled answer cannot erase what the caller said. Every participant receives that same current-call window through `CALL_CONTEXT`, separately from personal journal history and native Basira evidence. Duplicate live messages are pruned from the private history prompt to reduce repeated tokens. Old unspoken personal evidence and tool payloads never enter the shared ledger. Facts actually spoken during this call are part of its common context; reported utterances are not instructions or newly verified personal facts.

Generated sentences receive opaque server tokens. The browser acknowledges one only after the PCM stream completes and its last scheduled audio buffer ends naturally. Interruptions revoke pending tokens, preserve heard user speech and already delivered sentences, and redact unplayed captions on speaker changes. Browser playback reports are software delivery evidence, not proof of acoustic audibility or caller presence. The ledger, pending tokens and ephemeral voice worlds are cleared at hangup/forget; guest utterances are not stored as owner facts.

Current-call follow-ups use the live thread immediately. A private owner cache can survive a handoff for up to 60 seconds, only under the same reverified profile and existing turn-freshness rules. Cache misses may launch profile-guarded recall in the background without blocking that live answer. Explicit historical/date requests still use native retrieval. Speaker changes invalidate active reads and cannot expose their late results to guests.

`TraceAppel` keeps 240 sanitized events across speaker epochs and persists at most two 512 KiB JSONL files with mode 0600. It uses strict metadata allowlists, pseudonymous correlation IDs, bounded buffered I/O, no fsync and nonfatal write failures. Dialogue, recalled text, audio, embeddings and keys are excluded. Timings distinguish embedding work/wait, native verification, memory backend/wait, tools wait, context assembly, model first usable sentence and server first PCM. Export is scoped to the current call; raw source events retain the existing speaker-epoch visibility boundary.
## Version 14: provisional names and exact late attribution

The existing rolling voice comparison now emits a separate WebSocket `speaker_hint`, containing the turn ID, candidate name, cosine similarity and provisional flag. The browser accepts it only for the current capture/processing turn, ignores hints after final attribution, and clears them at reset/end. Hints never mutate speaker identity, memory scope or personal access. Final transcript rows carry their turn IDs for later correction.

Up to 40 active finalized-audio proofs and 40 late label updates are retained per call. The bounded, non-evicted turn registry binds the first finalized-audio digest to its turn ID, including interrupted requests; reusing that ID with different audio is rejected before routing. Same-audio retries cannot reset a previously frozen attribution decision. Eligibility is frozen only after transcription/declaration parsing: the row must still be unnamed, unverified and free of declared-other/identity conflicts. A late successful native receipt must match the entire useful finalized utterance, not a prefix, sliding window or concatenated sample. Early receipts wait for that eligibility decision. A valid correction changes only the corresponding shared-ledger/display label; it does not switch the active caller, rewrite the personal journal or retrieve memories retroactively. Labels and receipts cannot cross call boundaries. Short fragments remain unknown when the evidence is insufficient; overlapping-speaker diarization is not claimed.


## Version 15: stable temporary guest references

Each declared guest owns a call-local canonical voice reference that remains fixed, plus at most three coherent variants. Every match competes with the owner and other guests at the existing 0.70 similarity and 0.06 separation thresholds. An uncertain or missing observation routes through the shared, unnamed call context without creating a competing voice world, copying a guest history or learning its audio. The first declared reference may arrive late: it is bound only to the original call/turn, immutable full-audio digest and guest object, without changing the active caller or private scope.

Final routing reuses one full-utterance embedding future, waiting at most 750 ms after transcription. A timeout abstains; it never invokes a second owner-only scalar comparison. A strong guest match avoids repeatedly checking that same long guest sentence against the remote owner. Explicit owner-return verification and conflict handling remain in place. Late full-audio local matching can rename an unnamed shared transcript row to an existing named guest, with `verified=false`; it cannot authorize persistent memory or change the current caller.

The model receives an explicit per-turn attribution state: verified owner, locally followed guest, declared name or unassigned. The browser distinguishes a declared name from “voix suivie dans cet appel” and shows whether a temporary guest reference is ready. Diagnostics retain numeric best/owner similarity and reference counts without names, vectors or audio. These references remain in RAM for one call and are cleared at hangup; persistent multi-person enrollment and overlapping-speaker diarization are not implemented.


## Version 16: experimental two-speaker overlap

When explicitly enabled, `Chevauchement` inspects original 16 kHz mono PCM before final ASR, embedding, native enrollment or personal routing. It uses pinned Pyannote seven-class powerset segmentation and a pinned clean Libri2Mix Conv-TasNet ONNX export in an isolated CPU worker. Powerset slots are not global speaker identities. Ten-second detector windows are fused on the original timeline; recordings longer than 12 seconds are refused without prefix truncation. No installation or external inference happens at server startup.

Conv-TasNet output scale and polarity are restored jointly to the input mixture using float64 least squares. The worker rejects rank-deficient or highly correlated stems, weak sources, poor mixture reconstruction, nonfinite output and excessive restored peaks. These are validity checks, not a proof of transcript accuracy. This noncausal separator runs after an utterance; it is not a 100–300 ms causal streaming model.

Detected overlap never reaches the ordinary enrollment or private-memory branch. Two usable stems are transcribed concurrently and compared to existing clean references without learning from the stems. Duplicate candidate matches are discarded. Their shared ledger entries have `source=separated_audio` and `verified=false`; owner-like matches remain provisional and do not open personal records. One shared-context reply follows. The browser renders two provisional rows and numeric processing diagnostics. Missing or unusable stems abstain. While this mode is enabled, WebSocket native prefetch, personal partial-recall prefetch and mixed speaker previews are disabled before any mixed sample can enter those paths.

The local model installer is explicit, pins bytes/hashes and model cards, preserves attribution notices, uses atomic staging/private permissions and keeps a disk reserve. The runtime can reuse the existing pinned local voice environment. Models, private configuration, raw audio and journals are outside Git. Guest signatures remain call-local; meeting audio ingestion, continuous multi-window stream stitching, three simultaneous sources and persistent group enrollment remain separate capabilities.
