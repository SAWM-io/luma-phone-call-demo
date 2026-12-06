"""Bounded, metadata-only call traces. No dialogue, memory content or voice vectors.

Identifiers are pseudonymized with a process-local salt; use snapshot(original_id)
to read one call's trace. Persistence is buffered, optional and best effort. Only
the active JSONL file and one rotated file are retained, without audio-path fsync.
"""
from collections import deque
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import stat
import threading
import time

MAX_BYTES = 512 * 1024
MAX_EVENTS = 240

KINDS = frozenset("""
trace.unknown call.start call.started call.end call.ended call.context
turn.start turn.started turn.done turn.complete turn.cancelled turn.error
speaker speaker.preview speaker.scores speaker.changed speaker.verified
speaker.native_receipt speaker.prefetch speaker.conflict speaker.assigned
speaker.pending speaker.error speaker.native_error
speaker.relabel speaker.relabelled speaker.reference
speaker.sample speaker.recheck speaker.name_requested speaker.validation language.changed
overlap.analysis overlap.gated
memory.query memory.result memory.error memory.prefetch memory.confirmed
memory.started memory.done memory.wait memory.cache memory.reuse memory.route
memory.timeout memory.cancelled context.append context.snapshot context.build
context.ready context.shared context.used context.event context.window
agent.start agent.done agent.error llm.attempt llm.finish llm.failure llm.retry
llm.recovered generation.start generation.done generation.first_sentence
audio.first_chunk audio.cancelled tts.start tts.done tts.error stt.partial stt.final
metric client.metric latency.stage latency.wait latency.metric usage
""".split())

STAGES = frozenset("""
stt voice voice_embedding speaker routing memory recall context tools llm tts
playback generation native native_voice memory_retrieval call_context
context_build generation_first_sentence transcription identification inscription
rappel_memoire reponse ecoute sonnerie termine
stt_final_ms speaker_embedding_ms speaker_embedding_wait_ms speaker_routing_ms
speaker_verification_ms native_verification_ms native_wait_ms memory_backend_ms
memory_wait_ms memory_total_ms recall_ms llm_total_ms llm_first_token_ms
llm_first_sentence_ms tts_first_chunk_ms first_sound_ms barge_in_ms
speech_end_to_first_sound_ms server_response_ms context_build_ms call_context_ms
shared_context_ms queue_wait_ms tools_wait_ms turn_total_ms
tts_server_first_chunk_ms call_first_sentence_ms
overlap_analysis_ms overlap_transcription_ms overlap_matching_ms
""".split())

STATUS = frozenset("""
ok pending timeout cancelled error ready unavailable hit miss stale completed
skipped started partial done accepted confirmed failed fresh cached live unknown
uncertain match different known rejected verified abstain guest owner none reused
clean overlap
""".split())
METHODS = frozenset("""
basira local_owner temporary_speaker local native wespeaker shared_call
journal_local cloud cached prefetch live l1 l2 l3
""".split()) | {"Basira", "Basira voice", "WeSpeaker"}
REASONS = frozenset("""
none unknown not_requested not_verified no_memory_evidence profile_changed
scope_changed speaker_changed topic_changed expired stale_scope unavailable
pending cancelled verified_owner invalid_optional_annex kept_delivered_speech
provider_timeout read_timeout deadline cache_hit cache_miss explicit_history
shared_continuation cache_warm insufficient_audio ambiguous different_voice
late_receipt matched missing_reference buffer_full io_error final_audio anonymous_speaker retained_speaker
""".split())
CODES = frozenset("""
provider_timeout provider_network provider_blank_json provider_blank
provider_json_invalid provider_json_truncated provider_json_schema
provider_stream_error provider_size provider_no_key cartesia_network
cartesia_not_configured cartesia_invalid_audio cartesia_audio_limit
cartesia_unavailable tts_unavailable dialogue_error generation_indisponible
""".split()) | {f"{provider}_http_{status}" for provider in ("provider", "cartesia")
                  for status in (400,401,403,404,408,409,422,429,500,502,503,504)}
ENUMS = {
    "language": frozenset({'fr','en'}),
    "name": STAGES, "stage": STAGES, "phase": STAGES,
    "method": METHODS, "status": STATUS, "state": STATUS,
    "reason": REASONS, "decision": STATUS, "code": CODES,
    "cache": STATUS, "level": frozenset({"L1", "L2", "L3"}),
    "scope": frozenset({"call/shared", "call/speaker", "call/speaker/temporary",
                        "person/private", "temporary_call", "shared", "private", "speaker", "call"}),
    "agent": frozenset({"speaker", "conversation", "memory", "web", "documents", "business"}),
    "mode": frozenset({"json", "plain", "plain_recovery", "plain_speech"}),
    "finish_reason": frozenset({"stop", "length", "content_filter", "tool_calls"}),
}
BOOLS = frozenset("cache_hit prefetch provisional reused partial historical native_pending".split())
COUNTS = frozenset("""
source_count sources_count context_events_count participant_count
received played queued count history_turns shared_turns private_sources
shared_events attempt attempts spoken_sentences prompt_tokens completion_tokens
chars nonspace_chars candidate_count reference_count guest_count
""".split())
DURATIONS = frozenset({"ms", "elapsed_ms", "wait_ms", "backend_ms", "duration_ms",
                       "cache_age_ms", "sample_ms", "voiced_ms"}) | {s for s in STAGES if s.endswith("_ms")}
RATIOS = frozenset({"score", "best_score", "owner_score", "margin", "threshold", "match_threshold", "margin_threshold"})


class TraceAppel:
    """One instance per local line; no global log handlers or shared locks.

    `event` returns a sanitized row, `snapshot(call_id)` returns independent row
    copies for that call across epochs. `flush`/`close` are optional lifecycle
    hooks; in-memory traces remain usable after any filesystem failure.
    """
    def __init__(self, root, *, persist=True, max_bytes=MAX_BYTES):
        self.root = Path(root)
        self.persist = bool(persist)
        self.max_bytes = max(512, min(MAX_BYTES, int(max_bytes)))
        self.path = self.root / "trace-appel.jsonl"
        self.previous = self.root / "trace-appel.1.jsonl"
        self._salt = secrets.token_bytes(32)
        self._rows = deque(maxlen=MAX_EVENTS)
        self._pending = []
        self._pending_bytes = 0
        self._sequence = 0
        self._last_flush = 0.0
        self._lock = threading.RLock()
        self.write_failures = 0

    def _tag(self, category, value):
        if type(value) is not str or not value or len(value) > 256:
            return None
        if category == "speaker" and value in {"owner", "guest", "pending", "uncertain"}:
            return value
        raw = (category + "\0" + value).encode("utf-8", "replace")
        return category + "_" + hashlib.blake2s(raw, key=self._salt, digest_size=12).hexdigest()

    def event(self, kind, call_id=None, turn_id=None, epoch=None, speaker_id=None, **data):
        row = {"type": kind if type(kind) is str and kind in KINDS else "trace.unknown",
               "at_ms": round(time.time()*1000)}
        for field, category, value in (("call_id", "call", call_id),
                                       ("turn_id", "turn", turn_id),
                                       ("speaker_id", "speaker", speaker_id)):
            tag = self._tag(category, value)
            if tag is not None:
                row[field] = tag
        if type(epoch) is int and 0 <= epoch <= 1_000_000_000:
            row["epoch"] = epoch
        dropped = 0
        for key, value in data.items():
            if key in ENUMS and type(value) is str and value in ENUMS[key]:
                row[key] = value
            elif key in BOOLS and type(value) is bool:
                row[key] = value
            elif key in COUNTS and type(value) is int and 0 <= value <= 1_000_000:
                row[key] = value
            elif key in DURATIONS and type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 86_400_000:
                row[key] = round(value, 3)
            elif key in RATIOS and type(value) in (int, float) and math.isfinite(value) and -1 <= value <= 1:
                row[key] = round(value, 6)
            else:
                dropped += 1
        if dropped:
            row["redacted_fields"] = dropped
        with self._lock:
            self._sequence += 1
            row["seq"] = self._sequence
            self._rows.append(row)
            if self.persist:
                encoded = (json.dumps(row, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")
                self._pending.append(encoded)
                self._pending_bytes += len(encoded)
                if (len(self._pending) >= 32 or self._pending_bytes >= 4096
                        or time.monotonic() - self._last_flush >= .25
                        or row["type"] in {"call.end", "call.ended", "turn.done", "turn.complete"}):
                    self._flush()
            return dict(row)

    def snapshot(self, call_id):
        tag = self._tag("call", call_id)
        if tag is None:
            return []
        with self._lock:
            return [dict(row) for row in self._rows if row.get("call_id") == tag]

    @staticmethod
    def _open(path, flags):
        fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("Trace destination must be a regular file")
            os.fchmod(fd, 0o600)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _flush(self):
        pending, self._pending = self._pending, []
        self._pending_bytes = 0
        self._last_flush = time.monotonic()
        if not pending or not self.persist:
            return
        fd = None
        try:
            if self.root.is_symlink():
                raise OSError("Symlink trace root")
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            # An old oversized log must not defeat the current retention bound.
            for path in (self.path, self.previous):
                if path.exists() and path.stat().st_size > self.max_bytes:
                    old = self._open(path, os.O_WRONLY | os.O_TRUNC)
                    os.close(old)
            fd = self._open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND)
            for line in pending:
                if len(line) > self.max_bytes:
                    self.write_failures += 1
                    continue
                if os.fstat(fd).st_size + len(line) > self.max_bytes:
                    os.close(fd)
                    fd = None
                    os.replace(self.path, self.previous)
                    fd = self._open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND)
                start = os.fstat(fd).st_size
                try:
                    view = memoryview(line)
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError("Trace write made no progress")
                        view = view[written:]
                except OSError:
                    # Preserve complete JSONL records after a partial/full-disk write.
                    try:
                        os.ftruncate(fd, start)
                    except OSError:
                        pass
                    raise
        except OSError:
            self.write_failures += 1
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    self.write_failures += 1

    def flush(self):
        with self._lock:
            self._flush()

    def close(self):
        self.flush()
