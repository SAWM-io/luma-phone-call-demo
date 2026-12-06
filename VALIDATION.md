# Validation · 6 December 2026

## Version 24 · retained focus and guarded background validation

The full Python run passed **601 tests in 33.410 seconds, with one optional native-language test skipped**. That installed FR/EN file/stream ASR check passed separately in 2.746 seconds. Full and progressive Chrome regressions passed with zero JavaScript errors. The progressive fixture verifies retained caller names, unverified rows, real speaker replacement, reset and rejection of stale same-call revisions.

Two final real Flash requests with [synthetic retained-caller context](essais/suivi-interlocuteur-v24.json) kept the name Camille and recovered the quoted Luxembourg budget/reserve in English/French. No audio, private memory, native Basira call or human identity was used in this qualification. These are generated-text checks, not end-to-end voice timing.

Regression coverage separates call-long conversational identity from exact current-turn proof. Clean short/missing/weak English observations and pauses retain the established owner or named guest with pending confirmation. Raw uncertainty/unavailability pauses association without inventing a different person; overlap, handoff, contradictory identity and sufficiently strong full-sample change clear active focus. UI revisions reject older late focus updates. Provisional shared associations do not verify a quote, learn a phantom guest, write a private journal or expose personal memory.

Display-change tests preserve the 0.80 challenger/0.10 margin hysteresis with a complete-take minimum of 700 useful milliseconds, the full-take two-second minimum for an anti-focus score at or below 0.20, and the independent unchanged 0.70/0.06 owner verification thresholds. Short previews at or below 0.38 are suspicions rather than irreversible take-level changes. A fuller score at or below 0.20 over at least two useful seconds, or a reliable known challenger with at least 1.4 seconds, remains a WebSocket barrier.

The RAM candidate-window tests cover 700 ms useful-speech minima, 0.66 similarity to both first/recent vectors, rejection of weak similarity chains, unique digests, three-second emission, a fixed twenty-second lifetime, six-clip/twelve-second bounds, reset and cancellation. Controller checks use fake native services to validate that an aggregate receipt can improve future comparisons only. Generation/profile/focus guards discard late barrier-crossing work; current identity, private context and historical quote/journal attribution remain unchanged until a fresh ordinary capture is verified.

A user-supplied live trace motivated the change but is diagnostic, not independently labelled human-speaker ground truth. No new Cloud experiment, human recognition benchmark or physical end-to-end latency measurement is claimed. The v23 real-local synthetic cross-language receipt and its English ASR semantic failure below remain historical; they are not rerun or relabelled as v24 human validation.

## Version 23 · cross-language diagnostics and stable guest naming

The full Python suite passed **554 tests in 29.823 seconds, with one optional native-language test skipped**. Full and progressive Chrome regressions passed with zero JavaScript errors, using simulated services and synthetic microphone input. The optional installed FR/EN file/stream ASR check passed separately in 2.600 seconds on its standard synthetic fixtures; that result is separate from the accented-Thomas semantic failure below.

[The local synthetic receipt](essais/voix-fr-en-v23.json) uses the real installed WeSpeaker extractor, a French Thomas reference, a distinct French sentence, two English sentences from the same Thomas engine, and Amélie/Samantha negative controls. Full French-to-English cosines were 0.95055 and 0.91907; the distinct French control scored 0.93663. Both English one-second and 1.4-second tails retained the owner candidate with the existing all-competitor margin. Every 700 ms tail contained less than 700 ms of useful speech and correctly abstained, as did a 600 ms and a silence control. The different engines did not match the owner. Guest-control full clips also served as their own guest references, so those self-matches are not independent guest-recognition trials.

The same Thomas English PCM was passed to real installed English ASR. Its transcript retained “conversation” but missed the expected “budget” and “condition” keywords; this semantic check **failed**. Thomas is a French engine reading English, not a naturally bilingual human. The receipt preserves this failure alongside the successful local voice comparisons rather than treating transcription and identification as one result. Peak temporary audio storage was 329,626 bytes; no model download, physical microphone, human recording, provider call, personal-memory operation or native Basira identification occurred.

Controller tests use simulated native services to exercise anonymous-to-owner recovery, exact-sample/freshness gates, at least three useful seconds, a maximum of three native retries per SID, twelve-second cooldown and replay refusal. Naming tests cover ready unnamed voices during a topic, full-playback acknowledgement, one delayed unheard retry, cancellation, per-voice bounds, declarations and reset. English declaration parsing and temporary labels do not establish owner identity or private-memory permission. These are control-flow tests, not evidence that the actual native backend recognizes bilingual humans.

Earlier v22 ASR and v21 voice receipts below remain historical experiments with different fixtures. This v23 diagnostic does not establish a population error rate, native cross-language accuracy, a real-human result or physical telephone end-to-end latency.

## Version 22 · durable attributed conversations and bilingual control

The final full Python run passed **512 tests in 29.833 seconds, with one optional native-language test skipped**. That native test passed separately in 4.203 seconds. Full and progressive Chrome regressions passed with zero JavaScript errors, including the English “Hello” opening, provisional labels without private authority, historical attribution correction and topic status.

The v22 regression work uses simulated SDK/model services, actual local SQLite persistence and Chrome with a simulated microphone. It covers immutable heard/played quotes, signed append-only attribution revisions, unknown/candidate separation, correction idempotency, exact-proof-only verification, durable local projection, receipt status, fresh-owner profile bindings, restart lookup, callback metadata, scope expiry and explicit forgetting. Existing personal-journal behavior remains covered.

Topic/controller cases distinguish Free invoice identifiers from Luxembourg and other places, closed from current subjects, dated evidence from current evidence, and cross-speaker shared quotes from personal memory. A deterministic completion/farewell does not reread a closed subject. Pure French/English language controls retain active context without recall; mixed language/business requests retain their business topic. The pre-call selector and live language preference are separate from voice identity; installed ASR/TTS locale handling is retained.

[The native bilingual receipt](essais/audio-fr-en-v22.json) checks real installed Apple file and progressive transcription with synthetic French/English speech. Both recovered the expected words and emitted a partial before end of input. File/stream component observations were 300/345 ms for French and 492/467 ms for English; capture, speaker verification, recall, reply generation and playback are excluded. No download or provider API call was required.

New v22 qualification does not perform Cloud writes, Cloud recall or new provider generation. A local projection or mocked accepted/confirmed job is not evidence that a real remote event was written. Cache-space rechecks, new-audio proof suspension and preference for newer local attribution over an older native original remain covered. Fresh proof permits history from at most eight newly bound active conversation scopes; older unbound history is not automatically migrated. Access expires after 48 hours without remote deletion. Forgetting removes local projection/bindings and attempts entity purge; the historical test key's denied purge is still unconfirmed. Earlier real-provider and synthetic receipts below remain historical, not new v22 measurements. No real-human recognition rate, physical telephone end-to-end latency or universal transcription/attribution accuracy is claimed.

## Version 21 · short-sentinel continuity and bounded owner variants

The final full Python run completed **423 tests in 24.636 seconds, with one optional English test skipped**.

Regression coverage distinguishes a soft focus hold from private authorization: one clean weak/missing observation up to 1.4 seconds, a two-second deadline, no replay extension, cancellation on raw uncertainty/overlap or a handoff/change/ambiguous competitor, and comparison against all voices during the hold. A fuller retry uses only audio from the current take. Competitor margins use unrounded scores; a different voice or ambiguity found by the fuller retry closes soft focus and private preview. Owner-learning cases require at least two useful seconds from complete verified clean original speech, an immutable canonical with a 0.70 floor, a 0.06 competitor margin and at most three auxiliary references. Weak chains, grace observations, guests and mixed/handoff samples cannot teach owner references.

[The local v21 receipt](essais/continuite-v21.json) uses one existing synthetic Thomas/Amélie fixture, the installed WeSpeaker extractor and real raw overlap detection. None of six unmodified one-second windows lacked an embedding, so this fixture does not establish a universal one-second extractor failure. Appended pauses of 400/600/800 ms reduced the last second to 600/400/200 ms of useful speech and produced no short embedding; fuller three-second audio from the same take matched the synthetic owner reference at 0.94688/0.94326/0.93627. These longer embeddings took about 36–41 ms each, a component cost rather than measured end-to-end latency. Five synthetic guest-tail controls allowed no owner fallback.

The reference and tested windows share the same source utterance. This is a limited continuity fixture, not independent human enrollment/recognition or a population false-acceptance estimate. No native identity API, provider API, personal-memory operation, physical microphone or playback was used. Earlier v20 real-Flash observations and replay validation below retain their original scope; they are not new v21 measurements. No real-human recognition rate, physical telephone end-to-end result or latency improvement is claimed.

## Version 20 · adaptive routing, scoped recall and clean capture

The final full Python run completed **392 tests in 22.783 seconds, with one optional English test skipped**. The final focused capture group also passed all 16 tests; this is a focused grouping, not 16 additional independent tests. Full and progressive Chrome regressions passed with zero JavaScript errors, using simulated services and synthetic microphone input. The progressive suite checks verified owner labels only for clean `live_audio`, rejection of verified separated stems, preservation of server-authorized owner state after `/respond`, provisional guest continuity, adaptive one/multiple-voice counters and capture during a delayed prior ingestion.

Adaptive-mode tests retain the original mixed-audio guard and mandatory final private comparison. A mode or observation count is a soft cost-planning estimate, not identity proof or a physical headcount. WebSocket and final observations may describe the same take. Tests also cover speculative recall lineage, bounded 60-second cache reuse, sealed-cache restoration only after a fresh owner match, dated-query priority, full clean capture proof, stale receipt/response rejection and new-audio invalidation. An eight-follow-up controller regression retains the historical 85,000-euro amount and 5% condition in model input without increasing the recall count. A new Nairobi topic cannot use the Luxembourg same-dossier shortcut.

### Actual qualification and replay are separate

[The synthetic v20 qualification receipt](essais/pertinence-v20.json) records the exact boundary:

- **Before the cache fix:** two real DeepSeek Flash requests used synthetic audio and mocked native owner identity/personal memory. The retained first reply correctly stated the historical 85,000-euro budget and 5% reserve, distinguishing the current 45,000 euros. The second reply passed its historical-amount assertion, but its exact text was not retained and its condition was not checked: the run stopped at the redundant-read assertion.
- **After the cache fix:** real Apple ASR, WeSpeaker and overlap detection ran on the two synthetic recordings. No new Flash request was made. The first retained real reply was replayed for both turns through actual model-payload assembly with network access stubbed. Both clean-owner capture assertions passed; fake recall counts were 1 then 1, and both model payloads contained the historical amount and condition. This qualifies routing, payload relevance and cache reuse, not a newly generated post-fix answer.
- **Native Basira scope:** owner identity and personal recall were mocked throughout this receipt; real Basira reads, writes and purges were zero. There was no physical microphone or playback. Earlier native Basira checks below are separate experiments, not evidence that this v20 probe used production personal memory.

The receipt reports Apple ASR at 160.2 and 155.1 ms for 8.0- and 4.6975-second recordings. Clean overlap detection took 155.4 ms on the first input and 7.9 ms on the second. Valid WeSpeaker observations ranged from 59.4 to 116.6 ms; its one-second observation was invalid. These are component processing times, excluding audio acquisition, cloud response and playback. They do not establish 100–300 ms recall, subsecond human dialogue, an eight-second maximum, human recognition accuracy or physical telephone end-to-end latency.

The remaining sections retain historical validation snapshots. Their test counts, thresholds and latency observations describe their named versions rather than the current full suite.

## Version 19 · faster guest continuity and natural repetition

The same synthetic two-voice fixture becomes ready at three seconds of captured audio with one-second scans and a three-second rolling window, versus the previous four-second observation. Readiness still requires two coherent independent observations, at least 700 ms of new coverage per observation and two seconds of unique useful speech. Guest classification accepts 0.66 cosine similarity while owner/private matching and canonical learning remain 0.70. Margin, ambiguity, replay and owner-alias protections remain enforced. This is not a calibrated identity probability or a human recognition benchmark.

Weak guest matches do not add embeddings, template audio or raw PCM for a later owner-identification check. A regression with a 900 ms guest anchor and a later 2.4-second cosine-0.67 continuation keeps the guest thread without triggering native owner comparison, enrolment or personal recall. French/English tests exercise natural repeat requests across unusable stems, uncertain/unavailable analysis, failed ASR, oversize input and short blank speech; technical diagnostics remain available without being spoken.

## Version 18 · conversation continuity and French/English

329 Python tests ran in 22.761 seconds with no failures (one optional native-language test skipped in the general run and passed separately). Both full and progressive Chrome suites passed with zero JavaScript errors. New regressions cover unknown → verified owner → unknown context, played versus unplayed replies, shared-entity reuse on explicit callback, fresh private authorization, old playback-token rejection, monotonic event ordering and permanent-end isolation. Language preferences survive voice changes and recent-context rollover; a greeting cannot override an explicit preference.

A real DeepSeek Flash completion answered in English and correctly recalled a synthetic proposal of Tuesday at ten from shared context in 713 ms, without personal-memory input or TTS. See [the synthetic dialogue receipt](essais/dialogue-anglais-v18.json).

The installed French SpeechTranscriber and English DictationTranscriber both passed file and progressive transcription with synthetic Apple voices. Both emitted a genuine partial result before end of input. The converted-audio timestamp clock was corrected to prevent the English dictation engine rejecting overlapping timestamps after resampling. A real English Cartesia synthesis used the existing configured voice, produced its first PCM after 262 ms and completed a 4.96-second synthetic phrase in 605 ms. Local English dictation recovered its day and time correctly. See [the audio-language receipt](essais/audio-languages-v18.json). These are component timings, not complete human-call latency or recognition guarantees.

Explicit local callbacks now retain finalized shared quotes, language and the same shared Basira conversation entity. The next physical call has fresh speaker/private state; no old audio token, personal journal or cached private evidence grants access. Ending the conversation clears the pending continuation. This continuation is RAM-only and is not restored after restarting the service. Cloud storage confirmation, active conversation context and authorized personal recall remain distinct.

## Version 17 · progressive voice fragments and shared threads

The actual local separator and WeSpeaker were exercised with the existing 5.837-second synthetic Thomas/Amélie mixture. Rolling windows follow the live controller schedule (0–2 s, 0–4 s, 2–5.837 s), with later source order deliberately reversed. Distinct voiced intervals are unioned, so overlapping windows and exact replays cannot inflate enrolment duration. Both temporary voices reached the three-second/two-observation readiness threshold after the second window, at four seconds of captured audio. With Thomas supplied as an owner reference, only the other voice acquired a temporary bank reference; the owner candidate added no bank audio or reference. These are synthetic continuity observations, not human recognition accuracy measurements. See [the audio-model receipt](essais/accumulation-v17.json).

A real Cloud Basira test wrote two explicitly synthetic shared-call events to a dedicated call entity, with no owner voice/profile involvement. Both jobs were confirmed after 5,011 ms; native recall took 891 ms and returned two complete validated, correctly attributed envelopes. Duplicate/unusable evidence was skipped. The entity-scoped cleanup request received `403 scope_denied` because the configured key lacks `memory:purge`; the local scope was closed, and remote deletion is **not confirmed**. No grants were changed. See [the call-memory receipt](essais/memoire-appel-v17.json).

The new headless Chrome capture test feeds original PCM through the actual browser VAD. Two eight-second chunks are ingested while the microphone remains active, including a deliberately stalled first ingestion. A reply waits for both chunks; clean and separated captions remain provisional, and progress from a previous call is ignored. This test makes no external API calls and does not use a physical microphone.

297 Python tests passed in 21.377 seconds. The full Chrome regression also passed with zero JavaScript errors, including duplex audio, echo rejection, interruptions, speaker handoff, callback, recall, purge and migration. These browser paths use simulated services and a simulated microphone.

An isolated full API probe additionally used actual rolling separation, WeSpeaker, Apple final ASR and one real DeepSeek Flash response. Both voices became ready at four seconds, retained their IDs through final ingestion and contributed separate quoted threads to the actual model prompt. Final ingestion took 757 ms and the shared-context Flash reply took 900 ms, excluding audio acquisition and TTS. The reply distinguished the calendar proposal from the contract-renewal question. All personal-memory operations remained zero. The first attempt produced no final separated rows and stopped before Flash; a second attempt passed, so this is not a reliability guarantee.

The local per-speaker context retains bounded literal quotes and topic words beyond the recent shared transcript. Native shared-call recall runs in parallel and supplies only validated call-scoped evidence when available; the first response does not wait for a cold remote lookup. None of these observations guarantees immediate recognition, intelligibility of very quiet/overlapping speech, three simultaneous voices, Teams capture or a complete subsecond voice response.

## Historical version 7 · scope and reproducibility

This update was tested on the existing Apple Silicon Mac with macOS French speech models, Python 3.14, Chrome, local Kokoro, the official Basira test API and DeepSeek Flash. Real-provider experiments used an isolated synthetic-voice profile, never the owner's voiceprint. The owner's private state was backed up before local deployment and was not replaced.

Automated simulations, synthetic speech through real providers, a browser with a simulated microphone, and a real human/carrier telephone call are different test categories. **No human/PSTN validation is claimed.** No carrier account or number is configured in this repository.

## Automated and browser results

- 70 Python tests passed, including the original regressions and new orchestration/privacy/streaming scenarios.
- Seven browser answer/microphone recovery checks passed.
- The full browser regression suite passed: echo rejection, preserved first phoneme, barge-in, queued-audio cancellation, French sentence boundaries, short/tonal noise, one-shot wait cues, callback, enrolment and forgetting. No JavaScript errors were observed.
- The browser regression scheduled adjacent speech buffers with **0 ms gap**. This verifies scheduling under the tested delivery conditions; it does not promise that a slow provider can never exhaust the buffer.
- Actual Apple streaming STT produced 19 partial/final updates on a synthetic French utterance. The first update arrived after 501 ms in the accelerated-input engine test. The independent file-STT regression had one word error out of eleven synthetic words.
- A real DeepSeek stream delivered its first complete spoken sentence after 949 ms in one isolated test. Actual public encyclopedia search returned three sources.
- A synthetic microphone played in real time through Chrome and the real service stack. The first answer was scheduled after **4,880 ms** from detected speech end. Barge-in stopped playback after **138.4 ms** from speech onset. Physical output was muted; the physical microphone was not used.

The console reports measured P50/P95/P99 and sample counts. With one observation, all three percentiles equal that observation; these are not production percentile estimates.

## Before / after, real services

Three paired runs used the same synthetic phrase and isolated Basira entity. The old path transcribed the completed recording, waited for memory, generated the entire reply, then synthesized the first sentence. The new path transcribed during incoming audio and streamed generated sentences to synthesis. Both runners shared the same Mac; this is a small diagnostic comparison, not a controlled production benchmark.

| Paired run | v6 first audio ready | v7 first audio ready | Speaker outcome |
| --- | ---: | ---: | --- |
| 1 | Failed with HTTP 503 during identification | 7,021 ms | v7 used temporary context after the check was unavailable |
| 2 | 8,717 ms | 4,584 ms | Both verified the synthetic owner |
| 3 | 5,319 ms | 4,342 ms | Both verified the synthetic owner |

For the **two comparable successful verified pairs**, the mean changed from **7,018 to 4,463 ms** (about 36% lower). The failed pair is retained in the record and excluded from that calculation. The clock stops when the first audio buffer is ready; this comparison excludes VAD, browser scheduling and PSTN. Do not equate it with the separate 4,880 ms browser observation.

Another three-turn synthetic run measured 6,642 ms for initial enrolment, then 3,768 and 3,770 ms for first audio readiness. Recall took 918 and 990 ms in those two turns. These were earlier intermediate measurements, not a guarantee for every request. Later read-lock and speaker-prefetch changes need a larger real-world sample before claiming a new latency distribution.

## Basira integration checks

The official SDK download matched the pinned SHA-256. Real TSST retrieval returned `basira-tsst-evidence/v1` with the expected space and entity; its evidence was validated. A real historical knowledge-time query returned an explicitly historical result, without substituting current evidence. A different synthetic voice was rejected and routed to guest context. Outbox completion is checked through real job receipts.

No native ODVL ranking or SAWM Cloud response call is claimed by this implementation. Luma's opinions use the existing evidence/revision contract and confirmed Basira-backed writes.

## Acceptance matrix

| Mission | Evidence | Remaining validation |
| --- | --- | --- |
| A · known person / automatic recall | Automated scenario, synthetic real-provider enrolment/recall, partial-text prefetch | Human repetition and a larger sample |
| B · change during the call | Automated fresh-verification and privacy tests | Real two-human handoff |
| C · same number, new person | Automated isolation; real different synthetic voice refused on callback | Real callers on a shared device |
| D · unexpected external question | Read-only specialist tests and a real Wikipedia query | Broader Brave search requires its key |
| E · concurrent research | Independent document/web branches checked for overlapping execution | Production documents and business API |
| F · interruption | Real Chrome synthetic-input stop at 138.4 ms; full echo/barge-in regression | Physical room/speakerphone conditions |
| G · correction | Current-turn correction and evidence revision tests | Domain-specific conflict resolution |
| H · hangup / resume | Existing callback tests plus real synthetic profile reuse | Real human callback |
| I · Basira unavailable | Recall-deadline and temporary-context tests | Extended outage/chaos campaign |
| J · no cross-person disclosure | Scope/integrity gates, guest isolation, short-audio gate, invalidation tests | Adversarial multi-person evaluation |
| K · long/noisy/accented speech | Echo, hesitation, short/tonal-noise regressions; French synthetic STT | Long human conversations, accents and overlapping speakers |
| L · latency comparison | Small paired real-provider comparison above | Representative P95/P99 benchmark |

## Remaining limits

The <1 second simple-turn and <2 seconds memory-turn targets are **not achieved by the measured full stack**. The <250 ms interruption target was met in the synthetic Chrome test. An eight-second bound cannot be guaranteed across external provider stalls or first enrolment. The older Kokoro measurements below use full sentence WAV chunks; version 10 adds progressive PCM playback within each sentence when Cartesia is selected.

This release supports one consented persistent owner profile per local line. Guests remain temporary; it is not a full directory of enrolled speakers. Voice verification is probabilistic, has no liveness protection and is not authentication. Three seconds of useful speech may be needed. Overlapping speakers, replay attacks and very short speaker handoffs require further work. Broader web search needs Brave credentials; Wikipedia alone does not establish current weather, prices or breaking news. The business integration is a read-only fictional catalogue, not an order/payment API.

Run the Python and Chrome commands in [SETUP.md](SETUP.md). Test evidence generated during development stays outside the repository unless it contains only explicitly labeled synthetic data and aggregate measurements.

## Version 8 recall regression

80 Python tests pass. Added cases cover an old topic beyond the last eight local turns and first ten Cloud results, French historical requests, an unrelated running prefetch, short same-speaker continuity, a short different speaker, uncertain-speaker isolation, retained user words after a failed answer, user-only native writes and local episodic recall during a Cloud outage.

A dedicated synthetic profile was created with the real Basira API and an explicitly labelled Luxembourg/April/robotics test episode. The corrected agent recovered that episode automatically on a callback, then continued it after a 1.3-second same-voice question. A different synthetic voice was routed to guest context. These tests use real Apple transcription, Basira, DeepSeek and the local continuity model; they are not a recovered human conversation and are not an end-to-end physical telephone latency benchmark. The synthetic voiceprint was deleted after validation.

Independent local checks on three different short phrases matched Thomas (cosine 0.825–0.872) and rejected Amélie (0.237–0.303). The warm comparison took 20–27 ms for those synthetic fixtures. This does not establish a general human-speaker error rate.

The earlier version's per-turn three-second gate could omit short personal turns, and interrupted generations could leave user-only input outside the Cloud outbox. The new path fixes those future omissions and can recover already-saved local episodes. It cannot reconstruct an old conversation whose transcript was never retained.

## Version 9 · speaker return and real Flash recovery

95 Python tests pass. New fault-injection cases check one retry for blank JSON and failed connections, no retry for authentication or cancellation, retained complete speech after a partial disconnect, and preservation of speaker metadata in the plain-speech recovery. Speaker tests cover owner → named guest → owner → same guest, distinct guest histories, name-only impersonation, contradictory declarations, a guest answering first and native owner recovery from multiple short same-voice takes.

An isolated real-provider run used Thomas as the enrolled synthetic owner and Amélie as a temporary voice declaring “ChatGPT”. The real stack produced owner → guest → guest → owner → the same guest, recovered the owner's name and private test episode on return, and retained the guest's terrace topic without disclosing that private episode. The returning owner question lasted 2.09 seconds; the returning guest question lasted 1.08 seconds. A second call answered by the guest first also restored the owner once sufficient verified audio arrived.

Crucially, this run reproduced an actual `provider_blank_json` failure. The bounded plain-speech retry recovered it and returned a spoken response in that turn, rather than a terminal “network exceeded” message. That guest turn took 2,048 ms for final transcription/routing/full text response in this test, excluding synthesis, VAD and physical playback. No end-to-end or population error-rate guarantee follows from it. The synthetic voiceprint was deleted after validation.

Four independent provider probes with the earlier payload happened to return valid JSON. The user-reported failures were therefore intermittent, not a permanently dead telephone transport. The old implementation also grouped JSON parse failures and HTTP transport failures under the same network message. The new implementation records the actual category without exposing content or credentials.
## Version 10 · Cartesia streaming

On 5 December 2026, 109 Python tests passed, including 14 new deterministic Cartesia/route tests. They cover first PCM before completion, split samples, explicit successful/error endings, authentication without retries or secret leakage, one retry before audio only, cancellation closing the upstream stream, fixed-filler-only caching and preserved loopback/origin guards. The existing Chrome call regression also passed with zero JavaScript errors.

A separate Chrome test used delayed synthetic PCM over actual HTTP and the real application JavaScript. It confirmed playback scheduling before synthesis completion, split frame/header handling, a 0 ms scheduled buffer junction, fetch cancellation closing the server connection, and audio cleanup after a midstream error. No microphone or external provider was used in that test.

Real Cartesia Sonic 3.6 calls used voice `47c38ca4-5f35-497b-b1a3-415245fb35e1` with public French test phrases. A direct provider probe received first PCM at 288 ms. Through the deployed local API, first PCM arrived at 186 ms, synthesis completed at 514 ms, and 53 PCM frames represented 3.28 seconds of speech. In headless Chrome with the real provider, the first scheduled sound was at 287 ms including the initial reserve, generation completed at 540 ms, and 48 scheduled buffers had a maximum scheduled gap of 0 ms. Interrupting a second public phrase aborted the fetch and settled its playback task in 1 ms; no subsequent audio buffers were started.

These are individual TTS-path observations, not end-to-end conversational latency or a physical acoustic measurement. The browser output was muted and no microphone was used. They exclude VAD, transcription, speaker verification, retrieval and language-model generation. Packet jitter and external-provider failures can still interrupt playback. The key stays in private server configuration, outside Git and browser payloads. Version 10 preserves the existing owner profile, journal and native Basira routing.
## Version 11 · guest handoff regression

113 Python tests passed. New regressions replay the reported named handoff, a corrected “Chat GPT” declaration, multiple guest follow-ups, unmatched voices without repeated name prompts, and an intentionally misleading streaming voice preview. The final routing test requires the complete utterance embedding and verifies the guest keeps the same speaker world. Guest/private-owner isolation and returning-owner verification remain covered. A model-payload test verifies a previously welcomed guest is no longer labelled as a new introduction.

A separate synthetic run used real Apple French transcription, WeSpeaker and DeepSeek Flash with Thomas and Amélie, through the actual `/api/dialogue/stream` route. Basira was replaced only in that isolated run by a synthetic memory adapter; no human voiceprint, owner journal or Cloud Basira data was changed. The sequence completed owner → “ChatGPT” guest → three guest follow-ups → owner, with one stable guest ID, preserved declared name, temporary guest-only writes, no owner evidence exposed to the guest, and no repeated phone introductions. Two real blank-output failures were recovered by the existing bounded streaming retry. The six text-path observations ranged from 238 to 2,049 ms and exclude synthesis, VAD and physical playback.

The operator's newly selected Cartesia voice `c9f95851-235c-458c-acfb-67cdb2558538` also returned valid French PCM in a real test, with first PCM at 213 ms. This is a TTS-only observation, not an end-to-end conversational guarantee. The selected voice is stored in private configuration; the public setup example remains configurable.
## Version 12 · return recognition and similarity evidence

124 Python tests pass. Regressions cover the exact false “c’est OK” identity claim, owner → temporary alias → genuinely different guest → owner, late native confirmation followed by a short owner turn, ambiguous candidate margins, scored output without raw voice vectors, and rejection of a positive streaming prefetch whose audio differs from the final utterance. Interrupted native checks cannot authorize the next turn. Without a local reference, that next turn requires its own fresh native comparison; the former single-check expectation was replaced for this reason. Existing memory-scope and same-voice declaration-conflict tests remain enforced.

The full Chrome call regression, streamed PCM regression and dedicated similarity-panel test pass with zero JavaScript errors. The panel test uses explicit synthetic fixtures to check both per-voice indices, provisional status and the uncertain/pending-native state. The PCM test still checks connection cancellation, early scheduling and zero scheduled junction gap; physical audio is muted and no microphone is used.

A separate isolated run used the real Cloud Basira native voice API and recall, Apple French transcription, WeSpeaker and DeepSeek Flash. Thomas represented a dedicated synthetic owner and Amélie a temporary guest declaring “TGPT”. The sequence completed owner → “c’est OK” owner follow-up → guest → guest follow-ups → returning owner → private dossier follow-up. The owner was correctly retained after “OK”, the guest kept one temporary speaker ID, guest generation received no owner memories, and the returning owner recovered the owner scope. Its local cosine similarity was 0.8211 against the native-verified owner reference and 0.1909 against the guest reference; the following owner turn scored 0.9294 and 0.2346 respectively. These are similarity observations from two synthetic voices, not calibrated identification accuracy, a human-voice benchmark or liveness protection. The dedicated synthetic voiceprint was withdrawn after the test. The actual owner profile, journal and voiceprint were untouched.
## Version 13 · shared live conversation and stage logs

157 Python tests passed, including 18 bounded-ledger tests, nine metadata-trace tests and six integrated shared-call cases. They verify speaker-labelled owner/guest/owner continuity, absence of unspoken private evidence from the shared thread, server-issued playback acknowledgements, cancellation revocation, retention of heard user speech, cross-epoch sanitized traces, call isolation and clearing at hangup. A barrier-based recall test proves that generation proceeds from the live thread while personal recall remains pending.

The Chrome call regression retains actually played conversation through a speaker handoff and still clears it for a new call. The PCM regression verifies natural-playback acknowledgements, absence of acknowledgements for cancelled/failed audio, redaction of unplayed captions on handoff and retention of played captions, with zero JavaScript errors. The last synthetic PCM run had a zero scheduled buffer gap and observed fetch cancellation in 126 ms; output was muted and no human microphone was used.

A separate three-turn run used real Apple French transcription, WeSpeaker and DeepSeek Flash with synthetic Thomas and Amélie voices and an isolated memory adapter. The owner proposed Tuesday morning; the guest proposed Friday afternoon; on owner return, Luma correctly attributed Friday afternoon to TGPT and contrasted it with the owner's Tuesday proposal. Text-path observations were 1,348 / 1,381 / 1,472 ms, excluding VAD, TTS and acoustic playback. No human profile or Cloud Basira data was changed in this run. Native Basira integration and owner scope were separately exercised in the version 12 run above; these tests do not establish human recognition accuracy or an end-to-end latency guarantee.
## Version 14 · progressive labels

The progressive-speaker integration suite passes seven cases: exact late full-utterance correction without scope/journal changes; named-guest protection; native prefix rejection for a longer final utterance; stale receipt rejection across calls; and receipt arrival before final transcription followed by an explicit guest declaration. Two further regressions cover interrupted-generation retries with different audio and immutable binding after event trimming/capacity refusal. The full regression suite has 164 tests.

Chrome fixtures verify live provisional names, unchanged memory authority, stale-turn/finalized-turn hint rejection, exact late row correction and cross-call update rejection, with zero JavaScript errors. The full call regression also passes. These are synthetic/simulated tests and do not establish human recognition accuracy. Short words and overlapping voices may remain unknown. No neighbouring utterance is used as a substitute for exact voice proof.


## Version 15 · stable guest references and safe slow comparisons

All 187 Python regression tests pass.

The guest-continuity suite covers delayed introduction, competing owner/guest vectors, long matched-guest turns without repeated native owner checks, exact late binding to the original guest, late unknown-row correction without current-scope changes, call reset, ambiguous voices, late declaration conflicts and the 12-second embedding limit. The historical version 14 source reproduced both the lost guest ID and false owner assignment under a controlled 400 ms embedding delay. Thirteen reference-unit cases cover canonical retention, bounded coherent variants, abstention, owner competition and alias reuse after a neutral turn. Eleven trace tests verify bounded numeric summaries and removal of private fields.

An isolated acoustic probe used the real WeSpeaker worker and local Thomas/Amélie synthetic speech for owner → guest → guest follow-up → owner → guest return. The guest retained one speaker ID and its declared ChatGPT name, with cosine similarities 0.8908 and 0.9201 on different sentences; the returning owner scored 0.9409. Guest generations received no owner memories. Basira and model adapters were synthetic for this probe; no microphone, human voiceprint or cloud write was used.

Chrome speaker fixtures pass, including the temporary guest badge, ready reference status and exact late guest labels without identity authorization. The full Chrome call regression passes with zero JavaScript errors. Guest signatures remain call-local RAM references and are cleared at hangup; these tests do not establish human recognition accuracy, overlap separation or persistent multi-person recognition.


## Version 16 · experimental two-voice overlap

All 241 Python tests pass: 21 provider cases, 16 installer cases and 16 controller cases supplement the previous suite and the separated-source authority regression. They cover powerset interpretation, original timeline bounds, fractional milliseconds, malformed frames, cancellation/restart, gain/polarity restoration, cancellation/weak-source rejection, model pins, private permissions, atomic installation, fail-closed routing, short shared replies, consent preservation, replay/call isolation and provisional-only source attribution. Chrome overlap and full-call fixtures pass with zero JavaScript errors.

The real CPU worker separated two locally generated French Apple voices (Thomas and Amélie) in a 5.837-second mono mixture. Equal-level separation improved permutation-invariant SI-SDR by 17.39 dB; the observed improvements were 17.13 dB with the second voice 6 dB quieter, 15.84 dB with added 20 dB background noise and 15.31 dB with a simple simulated echo. Silence and a single-voice control were classified clean with no stems. Separation computation ranged from about 209 to 273 ms on this Mac; capture, final ASR, reply generation and playback are excluded. Detector-only processing of the single-voice control took about 9 ms. These are one controlled voice pair and variations, not a human meeting benchmark.

An isolated API run used the actual separator, Apple French ASR and WeSpeaker, with mock cloud/chat adapters. Both original sentences were recovered, and the separated speakers matched their clean reference candidates (cosines 0.7359 and 0.9560). Both rows remained `verified=false`/`source=separated_audio`. Native comparison, owner-memory reads/writes and personal voice learning did not increase for the mixed turn. The actual owner profile and cloud data were untouched. See [the synthetic receipt](essais/chevauchement-v16.json).

The worker restores arbitrary source gain before PCM conversion and rejects near-cancelling/poorly reconstructed stems; mixture fit alone is not a quality guarantee. An earlier robotic-voice fixture did not separate reliably. Short clips can be transcribed in shared, unassigned scope without authorizing a speaker. Processing is noncausal after an utterance, capped at two overlapping voices and 12 seconds. Continuous Teams ingestion, streaming chunk stitching, three simultaneous voices, persistent group profiles and human-grade attribution accuracy are not established.
