"""Fragments are call-local evidence with exact provenance, never owner proof."""
import hashlib
import json
import math
import struct
import unittest

from accumulation_voix import VoiceAccumulator,MAX_PCM


def unit(index,dimension=16):return tuple(float(i==index) for i in range(dimension))


def angle(degrees):
    radians=math.radians(degrees)
    return (math.cos(radians),math.sin(radians))


def item(vector,seed=1,ms=1500,quality='clean',**extra):
    pcm=struct.pack('<h',1000+seed)*(ms*16)
    out={'vector':vector,'pcm':pcm,'voiced_ms':ms,'quality':quality,
         'source_digest':hashlib.sha256(pcm).hexdigest()}
    out.update(extra);return out


class Accumulation(unittest.TestCase):
    def test_pair_permutation_keeps_two_distinct_ids_and_needs_independent_coverage(self):
        bank=VoiceAccumulator()
        a=item(unit(0),1,quality='separated');b=item(unit(1),2,quality='separated')
        first=bank.observe_pair([a,b],'first',0,1500)
        self.assertNotEqual(first[0]['speaker_id'],first[1]['speaker_id'])
        self.assertTrue(all(not row['ready'] for row in first))
        second=bank.observe_pair([item(unit(1),3,quality='separated'),
                                  item(unit(0),4,quality='separated')],'second',1500,3000)
        self.assertEqual(second[0]['speaker_id'],first[1]['speaker_id'])
        self.assertEqual(second[1]['speaker_id'],first[0]['speaker_id'])
        self.assertTrue(all(row['ready'] and row['unique_ms']==3000 and row['observations']==2 for row in second))
        self.assertEqual(len(bank.ready_audio(first[0]['speaker_id'])),96000)

    def test_first_pair_allocation_does_not_depend_on_list_order(self):
        a=item(unit(0),1,quality='separated');b=item(unit(1),2,quality='separated')
        first=VoiceAccumulator().observe_pair([a,b],'one',0,1500)
        reversed_=VoiceAccumulator().observe_pair([b,a],'one',0,1500)
        # Each bank has an opaque call prefix; allocation serials are content-ordered.
        suffix=lambda row:row['speaker_id'].rsplit('_',1)[1]
        self.assertEqual(suffix(first[0]),suffix(reversed_[1]))
        self.assertEqual(suffix(first[1]),suffix(reversed_[0]))

    def test_sliding_windows_changed_audio_same_interval_and_replay_cannot_inflate(self):
        bank=VoiceAccumulator();original=item(unit(0),1,ms=2000)
        first=bank.observe_single(original,'a',0,2000)[0]
        changed=bank.observe_single(item(unit(0),2,ms=2000),'other-id',0,2000)[0]
        self.assertEqual(changed['unique_ms'],2000);self.assertEqual(changed['observations'],1)
        partial=bank.observe_single(item(unit(0),3,ms=2000),'sliding',1000,3000)[0]
        self.assertEqual(partial['unique_ms'],3000);self.assertEqual(partial['observations'],2)
        replay=bank.observe_single(original,'replayed',3000,5000)[0]
        self.assertEqual(replay['speaker_id'],first['speaker_id'])
        self.assertEqual(replay['unique_ms'],3000);self.assertEqual(replay['observations'],2)

    def test_three_seconds_in_one_observation_is_not_ready(self):
        bank=VoiceAccumulator();first=bank.observe_single(item(unit(0),1,ms=3200),'one',0,3200)[0]
        self.assertEqual(first['unique_ms'],3200);self.assertEqual(first['observations'],1)
        self.assertFalse(first['ready']);self.assertEqual(bank.ready_audio(first['speaker_id']),b'')
        # Merely sliding by 100 ms supplies no independent 700 ms observation.
        next_=bank.observe_single(item(unit(0),2,ms=3200),'slide',100,3300)[0]
        self.assertFalse(next_['ready']);self.assertEqual(next_['observations'],1)

    def test_useful_intervals_count_only_their_original_time_coverage(self):
        bank=VoiceAccumulator()
        first=item(unit(0),1,ms=2000,voiced_ms=1000,useful_intervals=[(0,1000)])
        r=bank.observe_single(first,'a',0,2000)[0]
        self.assertEqual(r['unique_ms'],1000)
        second=item(unit(0),2,ms=2000,voiced_ms=1000,useful_intervals=[(500,1500)])
        r=bank.observe_single(second,'b',500,2500)[0]
        self.assertEqual(r['unique_ms'],1500)
        self.assertEqual(len(bank._voices[r['speaker_id']].pcm),48000)

    def test_missing_useful_intervals_credit_conservative_voiced_ratio(self):
        bank=VoiceAccumulator()
        r=bank.observe_single(item(unit(0),1,ms=2000,voiced_ms=1000),'a',0,2000)[0]
        self.assertEqual(r['unique_ms'],1000)
        r=bank.observe_single(item(unit(0),2,ms=2000,voiced_ms=1000),'b',1000,3000)[0]
        self.assertEqual(r['unique_ms'],1500)
        self.assertEqual(r['observations'],1)

    def test_near_known_voices_abstain_without_forking_or_learning(self):
        bank=VoiceAccumulator()
        bank.set_candidates([{'speaker_id':'speaker_a','references':[angle(0)]},
                             {'speaker_id':'speaker_b','references':[angle(60)]}])
        r=bank.observe_single(item(angle(30)),'uncertain',0,1500)[0]
        self.assertEqual(r['status'],'ambiguous');self.assertEqual(bank.view(),[])
        # A middling similarity to just one known voice is not a new person.
        bank.set_candidates([{'speaker_id':'speaker_a','references':[angle(0)]}])
        r=bank.observe_single(item(angle(55),2),'middling',1500,3000)[0]
        self.assertEqual(r['status'],'ambiguous');self.assertEqual(bank.view(),[])

    def test_two_simultaneous_stems_cannot_merge_into_one_existing_candidate(self):
        bank=VoiceAccumulator();bank.set_candidates([{'speaker_id':'speaker_a','references':[angle(0)]}])
        pair=[item(angle(5),1,quality='separated'),item(angle(-5),2,quality='separated')]
        rows=bank.observe_pair(pair,'simultaneous',0,1500)
        self.assertTrue(all(row['status']=='ambiguous' for row in rows))
        self.assertEqual(bank.view(),[])

    def test_owner_candidate_never_creates_an_alias_audio_or_reference(self):
        bank=VoiceAccumulator();refs=[unit(0)]
        bank.set_candidates([{'speaker_id':'owner','references':refs}])
        r=bank.observe_single(item(unit(0)),'clean-owner',0,1500)[0]
        self.assertEqual(r['candidate_id'],'owner');self.assertIsNone(r['speaker_id'])
        self.assertFalse(r['ready']);self.assertEqual(bank.view(),[])
        rows=bank.observe_pair([item(unit(0),2,quality='separated',known_speaker_id='owner'),
                                item(unit(1),3,quality='separated')],'two',1500,3000)
        self.assertEqual(rows[0]['candidate_id'],'owner');self.assertIsNone(rows[0]['speaker_id'])
        self.assertEqual(len(bank.view()),1);self.assertEqual(bank.references('owner'),())
        self.assertEqual(bank.ready_audio('owner'),b'');self.assertEqual(refs,[unit(0)])

    def test_existing_guest_links_candidate_without_importing_its_name(self):
        bank=VoiceAccumulator()
        bank.set_candidates([{'speaker_id':'speaker_existing','references':[unit(1)],'name':'Alice'}])
        source=item(unit(1),1)
        r=bank.observe_single(source,'declared',0,1500)[0]
        self.assertEqual(r['candidate_id'],'speaker_existing')
        self.assertTrue(r['speaker_id'].startswith('speaker_live_'));self.assertIsNone(r['name'])
        self.assertFalse(bank.link_declared_name(r['speaker_id'],'Alice','wrong-turn',source['source_digest']))
        self.assertFalse(bank.link_declared_name(r['speaker_id'],'Alice','declared','0'*64))
        self.assertTrue(bank.link_declared_name(r['speaker_id'],'Alice','declared',source['source_digest']))
        self.assertEqual(bank.view()[0]['name'],'Alice')

    def test_quality_short_mixed_and_forged_digest_fragments_are_rejected(self):
        bank=VoiceAccumulator()
        bad=[item(unit(0),quality='separated'),item(unit(0),mixed=True),item(unit(0),uncertain=True),
             item(unit(0),quality_ok=False),item(unit(0),source_digest='0'*64),
             item(unit(0),ms=600),item((float('nan'),0.))]
        for i,source in enumerate(bad):
            self.assertEqual(bank.observe_single(source,str(i),0,1500)[0]['status'],'rejected')
        self.assertEqual(bank.view(),[])

    def test_eight_voice_limit_and_canonical_reference_and_audio_bounds(self):
        bank=VoiceAccumulator()
        for i in range(8):
            r=bank.observe_single(item(unit(i),i),'voice-'+str(i),i*1500,(i+1)*1500)[0]
            self.assertIsNotNone(r['speaker_id'])
        self.assertEqual(bank.observe_single(item(unit(8),9),'ninth',12000,13500)[0]['status'],'rejected')
        self.assertEqual(len(bank.view()),8)
        bank=VoiceAccumulator();sid=None
        for i,degrees in enumerate((0,10,20,30,40)):
            row=bank.observe_single(item(angle(degrees),i,ms=1000),'ref-'+str(i),i*1000,(i+1)*1000)[0]
            sid=row['speaker_id']
        self.assertEqual(bank.references(sid)[0],angle(0));self.assertEqual(len(bank.references(sid)),4)
        prior=bank.view()[0].copy()
        classified=bank.observe_single(item(angle(60),20,ms=1000),'drift',5000,6000)[0]
        self.assertEqual(classified['speaker_id'],sid)
        self.assertEqual(classified['reason'],'reference_match_only')
        self.assertEqual(classified['unique_ms'],prior['unique_ms'])
        self.assertEqual(len(bank.references(sid)),4)
        for i in range(6,23):bank.observe_single(item(angle(0),i,ms=1000),str(i),i*1000,(i+1)*1000)
        self.assertLessEqual(len(bank.ready_audio(sid)),MAX_PCM)

    def test_public_view_has_no_templates_audio_digests_or_private_permissions(self):
        bank=VoiceAccumulator();bank.observe_single(item(unit(0)),'one',0,1500)
        encoded=json.dumps(bank.view())
        for secret in ('vector','canonical','pcm','digest','references','verified','private'):
            self.assertNotIn(secret,encoded)

    def test_auxiliary_reference_classifies_but_cannot_learn_or_inflate_coverage(self):
        bank=VoiceAccumulator()
        sid=bank.observe_single(item(angle(0),1),'a',0,1500)[0]['speaker_id']
        self.assertTrue(bank.observe_single(item(angle(35),2),'b',1500,3000)[0]['ready'])
        before=bank.view();refs=bank.references(sid);audio=bank.ready_audio(sid)
        source=item(angle(75),3)
        update=bank.observe_single(source,'phonetic',3000,4500)[0]
        self.assertEqual(update['speaker_id'],sid);self.assertTrue(update['ready'])
        self.assertEqual(update['reason'],'reference_match_only')
        self.assertEqual(bank.view(),before);self.assertEqual(bank.references(sid),refs)
        self.assertEqual(bank.ready_audio(sid),audio)
        # A name may refer only to this exact registered, confidently classified
        # track. This neither authenticates the person nor changes their voice.
        self.assertTrue(bank.link_declared_name(sid,'Alice','phonetic',source['source_digest']))
        self.assertEqual(bank.references(sid)[0],angle(0))

    def test_auxiliary_classification_still_abstains_at_competing_voice_margin(self):
        bank=VoiceAccumulator();sid=bank.observe_single(item(angle(0),1),'a',0,1500)[0]['speaker_id']
        bank.observe_single(item(angle(35),2),'b',1500,3000)
        bank.set_candidates([{'speaker_id':'speaker_competing','references':[angle(115)]}])
        before=bank.view();audio=bank.ready_audio(sid)
        update=bank.observe_single(item(angle(75),3),'tie',3000,4500)[0]
        self.assertEqual(update['status'],'ambiguous');self.assertIsNone(update['speaker_id'])
        self.assertEqual(bank.view(),before);self.assertEqual(bank.ready_audio(sid),audio)

    def test_clear_revokes_old_audio_refs_and_registered_name_receipts(self):
        bank=VoiceAccumulator();source=item(unit(0))
        r=bank.observe_single(source,'one',0,1500)[0];sid=r['speaker_id']
        bank.clear()
        self.assertEqual(bank.view(),[]);self.assertEqual(bank.references(sid),())
        self.assertEqual(bank.ready_audio(sid),b'')
        self.assertFalse(bank.link_declared_name(sid,'Alice','one',source['source_digest']))


if __name__=='__main__':unittest.main()
