# Luma · Real-time voice memory

A SAWM voice-agent demo powered by Basira. Talk naturally, interrupt Luma, drop the local call and answer the callback. Basira verifies the speaker before Luma uses that person's memories. The agent can discuss an unexpected subject, search public information and consult authorized documents without returning every conversation to a sales script.

**Try it:** [Mac setup](SETUP.md), then open `http://127.0.0.1:8791`. Choose **Faire sonner**, **Décrocher**, and allow microphone access. Existing voice profiles are preserved. A new profile requires consent. The interface is French; explicit live requests select French or English speech. Repository documentation is English.

## Current release · version 20

An adaptive monitor estimates whether one voice is stable, a handoff needs checking, or multiple voices have been heard. This is a soft processing-cost hint, not a physical headcount or identity proof. Stable speech uses a lighter local sentinel; original-audio overlap detection and the full private-access comparison remain in place. Positive overlap anywhere in the take keeps mixed audio out of owner verification and personal writes.

Authorized owner recall can start alongside transcription. A bounded, profile-scoped 60-second cache survives ordinary follow-ups and is sealed during uncertainty rather than erased. An explicit same-dossier reference with a matching topic can reuse its evidence; dated history and a different named topic retain separate routing. A completed clean long-speech chunk can authorize its response from fresh full-sample proof. Starting new audio invalidates that proof and private response-cache replay. Shared dialogue and attributed speaker threads remain available through handoffs.

The final Python run completed **392 tests in 22.783 seconds with one optional English test skipped**. Full and progressive Chrome regressions passed with zero JavaScript errors. The [v20 qualification receipt](essais/pertinence-v20.json) distinguishes two real Flash requests made before the follow-up fix from the post-fix audio/payload/cache replay. Native owner identity and personal recall were mocked in that qualification. It establishes neither real-human recognition accuracy nor end-to-end telephone latency. See [validation](VALIDATION.md) for the exact scope.

## Release history

The following version notes describe their original implementation; the current behavior and thresholds are documented above and in [architecture](ARCHITECTURE.md).

Version 10 adds Cartesia Sonic 3.6 live speech with a configurable voice. PCM audio reaches the browser before the complete sentence has been synthesized. Interruption cancels the provider stream and scheduled playback. Keep your Cartesia key in the server environment or the private configuration described in [setup](SETUP.md#cartesia-live-streaming); it is never shipped to the browser. Kokoro remains available as an explicit local option.

Version 11 fixes repeated guest introductions after a handoff. Final speaker routing uses the complete utterance rather than an earlier rolling preview. The guest's declared name, including “Chat GPT”, and temporary conversation are retained when the voice matches; uncertain observations continue politely without restarting the name question. The owner’s private memories remain scoped to verified owner speech. Guest voice references and conversations stay in RAM for this call and are cleared at hangup, without silently creating persistent Basira profiles.

Version 12 adds visible live voice comparisons against the owner and each temporary guest, with a separation margin and an explicit uncertain state. “C’est OK” no longer creates a person named “Ok”. A real departure and verified return clears a stale declaration conflict. Late native confirmations can improve future local references without assigning old audio to the current speaker. Interrupted and mismatched samples cannot authorize another turn. Similarity percentages are indices, not calibrated identity probabilities.

Version 13 keeps one attributed live call thread across speaker changes. Each caller can continue what another participant just said, while personal Basira recall and durable writes remain tied to the verified owner. Shared assistant speech enters the thread only after a complete browser playback acknowledgement; cancelled replies are excluded and unplayed captions are redacted on handoff. Current-call follow-ups can proceed while owner recall runs in the background. The console retains call-wide stage timings and offers metadata-only log export.

Version 14 displays provisional speaker names alongside the live transcription while speech is arriving. These hints never grant personal-memory access. A late native receipt may correct an earlier unnamed transcript line only when it verifies that entire finalized utterance under the same call/profile; prefixes, mixed samples and declared-name conflicts cannot do so. Retagging changes the shared display/ledger only, never the active caller or personal journal. Very short or overlapping speech can remain unattributed.

Version 15 fixes guest-reference fragmentation and the slow-comparison fallback. A declared guest keeps a fixed call-local canonical reference; uncertain speech stays unnamed instead of creating competing voice groups. Late exact-turn embeddings can seed that guest or correct an unnamed shared row without opening personal memory. Final routing always compares all known voices, and the UI separates a declared name from a voice followed during this call. Guest signatures are temporary and cleared at hangup.

Version 16 adds an experimental two-voice overlap path. Original audio is checked before final speaker routing; detected overlap is separated into two aligned, provisional transcripts and answered in the shared call context. Mixed/separated audio cannot enroll a voice, teach personal references or authorize private memory. Missing, uncertain or unusable separation asks speakers to take turns. Processing is chunked after an utterance, with a 12-second limit; this is not a continuous Teams integration or a guarantee for three simultaneous voices. See [setup](SETUP.md#experimental-two-voice-overlap).

Version 17 analyses rolling original-audio windows while capture continues. Coherent clean/separated fragments build bounded, call-local voice references in parallel; repeated windows do not count twice. A reference needs at least three seconds of distinct useful speech and two coherent observations. Source order may swap without swapping participants. A fixed canonical reference controls learning, and uncertain matches abstain. Readiness is provisional continuity within this call, never a new persistent identity or permission to read personal memories. Long speech is ingested in eight-second chunks without restarting the microphone. Per-speaker quoted threads preserve earlier subjects beyond the recent shared transcript. Optional Cloud Basira call memory stores only heard user words and playback-confirmed Luma sentences in a separate call entity, with asynchronous receipts and validated recall. Guest references disappear at hangup; this remains a two-voice local demonstration, not a Teams connector.

Version 18 separates the conversation from each physical call. An explicit local callback retains finalized shared quotes, the conversation language and the original shared Basira scope, while private identity and voice references must be established again. Ending the conversation clears that pending continuation; continuation is held in this running process and does not survive a service restart. French/English requests now control an explicit conversation language across voice changes and long exchanges, including the model prompt, local Apple transcription and Cartesia synthesis. The console displays shared-call confirmations separately from the personal journal. Generated replies interrupted before complete playback remain excluded from heard-call memory.

Version 19 samples incoming original audio every second with a three-second rolling window. Temporary guest references need two coherent observations and two seconds of distinct useful speech; guest continuity accepts cosine similarity 0.66 with the existing 0.06 separation margin. Owner/private matching and canonical reference learning retain their 0.70 floor. Weaker guest matches classify only: they cannot teach references, accumulate owner-identification audio or authorize private memory. Unusable audio asks naturally for repetition; technical reasons remain in supervision. The enrolled owner's voiceprint belongs to the same persistent Basira entity as their personal memories. Guest voice references remain temporary, while their attributed heard words can persist in the shared conversation entity.

## What runs continuously

The microphone remains active while Luma speaks. An AudioWorklet applies adaptive speech detection and an echo-reference filter. PCM is sent over a local WebSocket to installed Apple speech engines, which emit partial transcripts. DeepSeek Flash streams its JSON response; only the spoken-text field reaches synthesis. Cartesia streams PCM when configured; the optional local Kokoro engine prepares sentence WAVs. The browser schedules output on one AudioContext timeline. Interruption stops queued audio and cancels obsolete generation and synthesis tasks.

Audio capture and text generation are streamed. Kokoro currently returns a WAV for each generated sentence; this is **not token-by-token waveform generation**. Playback can be continuous when the next buffer arrives in time. Network or synthesis stalls can still cause a gap. There is no zero-latency guarantee.

## Recognition, memory and expression

- A phone number and a declared name never authorize access to private memories. Basira verifies a fresh speech sample; short or uncertain turns receive temporary context.
- Speaker checks continue during an established call. Uncertainty closes current private access while retaining a sealed owner cache and trusted references. Fresh owner verification is required to reuse it; another voice cannot open it. A declared identity conflict stays separate until reverified.
- L1 retains live context; L2 retrieves relevant evidence automatically; L3 can use native Flashback for an explicit historical date. Evidence must pass scope, identifier and integrity checks.
- The durable outbox distinguishes queued, accepted, confirmed and failed writes. Recent local turns remain available while Cloud ingestion runs.
- Luma selects a warm, curious, enthusiastic, empathetic, composed or thoughtful delivery. Its revisable opinions are linked to evidence and projected only after the associated Basira write is confirmed. These are generated expressions and interpretations, not a claim of subjective feelings.

## Research and supervision

Read-only specialists handle public research, authorized local documents and the demonstration catalogue. They run in parallel when needed. The default public provider is Wikipedia search, explicitly an encyclopedia search. `BRAVE_SEARCH_API_KEY` enables broader web search. No private memory or voice ID is automatically added to public queries. The fictional lamp costs €49 including tax, has three brightness levels and eight-hour autonomy. Other specifications, payments and orders are unavailable.

The live console displays actual partial transcripts, speaker events and similarity when returned, agent activity, evidence supplied to the model, errors, cancellations, write receipts and measured latency distributions. Provider token usage is counted when returned; no monetary estimate is invented without a configured tariff.

See [architecture and boundaries](ARCHITECTURE.md), [configuration and deployment](SETUP.md), and [validation and measured limitations](VALIDATION.md). This is a local browser call simulator, with no configured carrier/PSTN connection.

## Version 8 · episodic recall

Known-call continuity now supports short follow-ups using an ephemeral local WeSpeaker anchor created only after Basira verifies the speaker. Match, different and uncertain outcomes stay distinct. The anchor is cleared on a speaker change, hangup or forgetting; no local template is written to disk. The optional pinned speaker runtime must be available for this path; otherwise short turns continue to abstain.

Historical requests such as “nos anciens dialogues sur le Luxembourg” trigger native paginated deep recall (up to 320 evidence items), topic selection and an independent search of the profile's earlier local episodes, including conversations older than the last eight turns. Generic callbacks load recent episodes automatically. Unrelated running prefetches are cancelled. Confirmed-owner words are retained even if the answer is interrupted or generation fails. Actual local dialogue is labelled separately from Cloud evidence, and missing episodes are never invented.

## Version 9 · returning speakers and provider recovery

The owner reference is retained for the duration of a call even when another person speaks. A declared guest name never disables subsequent voice checks. Separate temporary speaker worlds restore each guest's own live history; shared context contains only public demonstration topics. An owner match restores that person's native Basira context. Saying the owner's name alone cannot unlock it. A same-voice contradictory identity remains closed until reverified.

Voice observations run independently of transcription, with provisional local checks during incoming audio. If the owner has not yet been verified in this call, several short takes may meet Basira's three-second requirement only when they belong to the same confidently matched temporary voice world. Up to eight guest worlds and three local reference vectors per world are held in memory and cleared at hangup. Guests are not silently enrolled into persistent Basira profiles.

Flash failures now carry distinct transport/format categories. Structured output has a concrete format example and a larger token budget. A blank or unusable first response receives one bounded plain-speech recovery attempt before anything is spoken. A complete spoken field survives an invalid optional opinion annex, and already-delivered complete sentences are never replayed after a disconnect. Actual cancellation is propagated without retry.
