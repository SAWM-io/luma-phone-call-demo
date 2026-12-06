"""No dialogue/private data in bounded traces; persistence never breaks a call."""
import json
import math
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from trace_appel import MAX_BYTES, MAX_EVENTS, TraceAppel


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_strict_metadata_redaction_in_memory_and_disk(self):
        t = TraceAppel(self.root)
        row = t.event('latency.stage', call_id='caller_PRIVATE_SENTINEL',
                      turn_id='turn_PRIVATE_SENTINEL', speaker_id='PRIVATE_SENTINEL',
                      epoch=3, stage='memory_wait_ms', name='recall_ms', ms=123.4567,
                      sources_count=2, cache_hit=False, prefetch=True,
                      status='pending', method='Basira', reason='shared_continuation',
                      decision='uncertain', received=3, played=1, queued=2,
                      query='PRIVATE_SENTINEL', text='PRIVATE_SENTINEL',
                      api_key='sk_car_PRIVATE_SENTINEL', voice_vector=[.1,.2],
                      profile='PRIVATE_SENTINEL', sources=[{'text':'PRIVATE_SENTINEL'}],
                      state='PRIVATE_SENTINEL')
        t.flush()
        serialized = json.dumps(t.snapshot('caller_PRIVATE_SENTINEL')) + t.path.read_text()
        self.assertNotIn('PRIVATE_SENTINEL', serialized)
        self.assertNotIn('sk_car_', serialized)
        self.assertNotIn('voice_vector', serialized)
        self.assertEqual(row['stage'], 'memory_wait_ms')
        self.assertEqual(row['ms'], 123.457)
        self.assertEqual(row['sources_count'], 2)
        self.assertFalse(row['cache_hit'])
        self.assertTrue(row['prefetch'])
        self.assertEqual(row['received'], 3)
        self.assertNotIn('state', row)
        self.assertEqual(stat.S_IMODE(t.path.stat().st_mode), 0o600)

    def test_bilingual_voice_diagnostics_keep_only_metadata(self):
        t=TraceAppel(self.root)
        for kind in ('speaker.sample','speaker.recheck','speaker.name_requested','language.changed'):
            row=t.event(kind,call_id='PRIVATE_SENTINEL',speaker_id='speaker_PRIVATE_SENTINEL',
                        language='en',voiced_ms=3560,sample_ms=4000,reason='anonymous_speaker',
                        text='PRIVATE_SENTINEL',name='PRIVATE_SENTINEL',audio=b'PRIVATE_SENTINEL')
            self.assertEqual(row['type'],kind)
            self.assertEqual(row['language'],'en')
            self.assertEqual(row['voiced_ms'],3560)
        self.assertNotIn('language',t.event('language.changed',language='PRIVATE_SENTINEL'))
        t.flush()
        self.assertNotIn('PRIVATE_SENTINEL',t.path.read_text())

    def test_per_call_snapshot_keeps_epochs_but_never_other_calls(self):
        t = TraceAppel(self.root, persist=False)
        t.event('speaker.changed', call_id='call-a', epoch=1, speaker_id='owner')
        t.event('memory.result', call_id='call-b', epoch=2, sources_count=99)
        t.event('speaker.changed', call_id='call-a', epoch=3, speaker_id='guest-a')
        t.event('turn.start', epoch=5)
        a = t.snapshot('call-a')
        self.assertEqual([r['epoch'] for r in a], [1,3])
        self.assertEqual(len(t.snapshot('call-b')), 1)
        self.assertEqual(t.snapshot('unknown'), [])
        self.assertEqual(t.snapshot(None), [])
        a[0]['epoch'] = 999
        self.assertEqual(t.snapshot('call-a')[0]['epoch'], 1)
        self.assertFalse(t.path.exists())

    def test_speaker_summaries_keep_numeric_evidence_without_voice_content(self):
        t = TraceAppel(self.root)
        kinds = ('speaker.scores', 'speaker.preview', 'speaker.relabel',
                 'speaker.relabelled', 'speaker.reference')
        for epoch, kind in enumerate(kinds):
            row = t.event(kind, call_id='a', epoch=epoch, speaker_id='owner',
                          best_score=.85671234, owner_score=.21567891,
                          reference_count=4, guest_count=2, voiced_ms=1435.1256,
                          label='PRIVATE_SENTINEL', content='PRIVATE_SENTINEL',
                          audio=b'PRIVATE_SENTINEL', vectors=[[.1,.2]],
                          voice_vector=[.1,.2], api_key='sk_car_PRIVATE_SENTINEL')
            self.assertEqual(row['type'], kind)
            self.assertEqual(row['best_score'], .856712)
            self.assertEqual(row['owner_score'], .215679)
            self.assertEqual(row['reference_count'], 4)
            self.assertEqual(row['guest_count'], 2)
            self.assertEqual(row['voiced_ms'], 1435.126)
            self.assertEqual(row['redacted_fields'], 6)
        t.flush()
        serialized = json.dumps(t.snapshot('a')) + t.path.read_text()
        self.assertNotIn('PRIVATE_SENTINEL', serialized)
        self.assertNotIn('sk_car_', serialized)
        for forbidden in ('"label"', '"content"', '"audio"', '"vectors"', '"voice_vector"'):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual([r['type'] for r in t.snapshot('a')], list(kinds))

    def test_speaker_summary_values_retain_strict_numeric_bounds(self):
        t = TraceAppel(self.root, persist=False)
        for bad in (math.inf, math.nan, -1.1, 1.1, True, 'PRIVATE_SENTINEL'):
            row = t.event('speaker.scores', call_id='a', best_score=bad, owner_score=bad)
            self.assertNotIn('best_score', row)
            self.assertNotIn('owner_score', row)
        for bad in (-1, 1.5, True, 'PRIVATE_SENTINEL'):
            row = t.event('speaker.reference', call_id='a', reference_count=bad, guest_count=bad)
            self.assertNotIn('reference_count', row)
            self.assertNotIn('guest_count', row)
        for bad in (-1, math.inf, True, 'PRIVATE_SENTINEL'):
            self.assertNotIn('voiced_ms', t.event('speaker.preview', call_id='a', voiced_ms=bad))

    def test_unknown_text_fields_and_kinds_cannot_escape_as_labels(self):
        t = TraceAppel(self.root, persist=False)
        row = t.event('PRIVATE_SENTINEL', call_id='a', stage='PRIVATE_SENTINEL',
                      name='PRIVATE_SENTINEL', reason='PRIVATE_SENTINEL',
                      method='PRIVATE_SENTINEL', status='PRIVATE_SENTINEL')
        self.assertEqual(row['type'], 'trace.unknown')
        self.assertNotIn('PRIVATE_SENTINEL', json.dumps(row))
        self.assertEqual(row['redacted_fields'], 5)

    def test_ram_ring_is_bounded_across_epochs_and_calls(self):
        t = TraceAppel(self.root, persist=False)
        for i in range(MAX_EVENTS+90):
            t.event('turn.start', call_id='a', epoch=i)
        rows = t.snapshot('a')
        self.assertEqual(len(rows), MAX_EVENTS)
        self.assertEqual(rows[0]['epoch'], 90)

    def test_rotation_retains_only_two_bounded_private_jsonl_files(self):
        t = TraceAppel(self.root, max_bytes=1024)
        for i in range(150):
            t.event('latency.stage', call_id='a', epoch=i,
                    stage='speaker_embedding_ms', ms=i, status='ok')
        t.close()
        files = sorted(self.root.glob('trace-appel*.jsonl'))
        self.assertEqual(files, sorted([t.path,t.previous]))
        for p in files:
            self.assertLessEqual(p.stat().st_size, 1024)
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            for line in p.read_text().splitlines():
                self.assertEqual(json.loads(line)['type'], 'latency.stage')
        self.assertEqual(t.write_failures, 0)
        self.assertEqual(len(t.snapshot('a')), 150)

    def test_disk_failure_is_nonfatal_and_ram_trace_still_works(self):
        t = TraceAppel(self.root)
        with patch('trace_appel.os.open', side_effect=PermissionError('PRIVATE_SENTINEL')):
            row = t.event('turn.start', call_id='a', epoch=1)
            t.flush()
        self.assertEqual(row['epoch'], 1)
        self.assertEqual(len(t.snapshot('a')), 1)
        self.assertGreater(t.write_failures, 0)
        t.event('turn.done', call_id='a', epoch=1, status='ok')
        self.assertTrue(t.path.exists())
        self.assertNotIn('PRIVATE_SENTINEL', t.path.read_text())

    def test_partial_disk_write_rolls_back_the_incomplete_record(self):
        t = TraceAppel(self.root)
        t.event('turn.start', call_id='a')
        original = t.path.read_bytes()
        real_write = __import__('os').write
        n = 0
        def partial(fd, data):
            nonlocal n
            n += 1
            if n == 1:
                return real_write(fd, data[:7])
            raise OSError('disk full')
        with patch('trace_appel.os.write', side_effect=partial):
            t.event('turn.done', call_id='a', status='ok')
        self.assertEqual(t.path.read_bytes(), original)
        self.assertEqual(len(t.snapshot('a')), 2)
        self.assertGreater(t.write_failures, 0)

    def test_symlink_destination_cannot_overwrite_another_file(self):
        target = self.root/'private.txt'
        target.write_text('PRIVATE_SENTINEL')
        t = TraceAppel(self.root/'logs')
        t.root.mkdir()
        t.path.symlink_to(target)
        t.event('turn.start', call_id='a')
        self.assertEqual(target.read_text(), 'PRIVATE_SENTINEL')
        self.assertGreater(t.write_failures, 0)

    def test_nonfinite_and_non_numeric_metrics_are_dropped(self):
        t = TraceAppel(self.root, persist=False)
        for value in (math.inf, math.nan, 'PRIVATE_SENTINEL', True, -1):
            row = t.event('metric', call_id='a', name='recall_ms', ms=value)
            self.assertNotIn('ms', row)
        self.assertEqual(t.max_bytes, MAX_BYTES)


if __name__ == '__main__':
    unittest.main()
