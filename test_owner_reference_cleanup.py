"""Late exact native owner evidence revokes only ephemeral contaminated data."""
import copy
import math
import unittest

from accumulation_voix import VoiceAccumulator
from test_accumulation_voix import angle,item,unit


class OwnerReferenceCleanup(unittest.TestCase):
    def test_owner_alias_is_removed_with_audio_receipts_and_replay_bindings(self):
        bank=VoiceAccumulator();first=item(unit(0),1)
        alias=bank.observe_single(first,'alias_first',0,1500)[0]['speaker_id']
        bank.observe_single(item(unit(0),2),'alias_next',1500,3000)
        self.assertTrue(bank.link_declared_name(alias,'Nom déclaré','alias_first',first['source_digest']))
        old=bank._voices[alias];self.assertTrue(old.ready);self.assertTrue(old.pcm)
        real_source=item(unit(1),3)
        real=bank.observe_single(real_source,'real_guest',3000,4500)[0]['speaker_id']
        real_view=next(row for row in bank.view() if row['speaker_id']==real)
        result=bank.forget_owner_reference(unit(0))
        self.assertEqual(result['removed_speaker_ids'],[alias]);self.assertEqual(result['reset_speaker_ids'],[])
        self.assertEqual(bank.references(alias),());self.assertEqual(bank.ready_audio(alias),b'')
        self.assertEqual(old.pcm,b'');self.assertEqual(old.refs,[]);self.assertEqual(old.coverage,[])
        self.assertNotIn(alias,bank._seen.values());self.assertNotIn(alias,bank._receipts.values())
        self.assertFalse(bank.link_declared_name(alias,'Autre','alias_first',first['source_digest']))
        self.assertEqual(bank.view(),[real_view])
        self.assertTrue(bank.link_declared_name(real,'Alice','real_guest',real_source['source_digest']))
        replay=bank.observe_single(first,'replay_alias',4500,6000)[0]
        self.assertEqual(replay['candidate_id'],'owner');self.assertIsNone(replay['speaker_id'])
        self.assertEqual(len(bank.view()),1)

    def test_owner_auxiliary_resets_genuine_guest_but_preserves_id_name_and_canonical(self):
        bank=VoiceAccumulator();canonical=angle(0);owner=angle(40)
        first=item(canonical,1);second=item(owner,2)
        sid=bank.observe_single(first,'first',0,1500)[0]['speaker_id']
        ready=bank.observe_single(second,'second',1500,3000)[0]
        self.assertTrue(ready['ready']);self.assertEqual(bank.references(sid),(canonical,owner))
        self.assertTrue(bank.link_declared_name(sid,'Alice','first',first['source_digest']))
        result=bank.forget_owner_reference(owner)
        self.assertEqual(result['removed_speaker_ids'],[]);self.assertEqual(result['reset_speaker_ids'],[sid])
        self.assertEqual(bank.references(sid),(canonical,));self.assertEqual(bank.ready_audio(sid),b'')
        row=bank.view()[0]
        self.assertEqual((row['speaker_id'],row['name'],row['status']),(sid,'Alice','collecting'))
        self.assertEqual((row['unique_ms'],row['observations']),(0,0))
        self.assertEqual(bank._voices[sid].pcm,b'');self.assertEqual(bank._voices[sid].coverage,[])
        self.assertEqual(bank._seen,{});self.assertEqual(bank._receipts,{})
        self.assertFalse(bank.link_declared_name(sid,'Invalid delayed name','second',second['source_digest']))

    def test_stale_candidate_auxiliary_cannot_reintroduce_the_owner_template(self):
        bank=VoiceAccumulator();canonical=angle(0);owner=angle(40)
        sid=bank.observe_single(item(canonical,1),'first',0,1500)[0]['speaker_id']
        bank.observe_single(item(owner,2),'contaminated',1500,3000)
        bank.forget_owner_reference(owner)
        bank.set_candidates([{'speaker_id':sid,'references':[canonical,owner]},
                             {'speaker_id':'speaker_owner_alias','references':[owner]}])
        self.assertEqual(bank._candidates,{sid:(canonical,)})
        before=copy.deepcopy(bank.view())
        result=bank.observe_single(item(owner,3),'late_old_candidate',3000,4500)[0]
        self.assertEqual(result['candidate_id'],'owner');self.assertIsNone(result['speaker_id'])
        self.assertEqual(bank.view(),before);self.assertEqual(bank.references(sid),(canonical,))
        self.assertEqual(bank._seen,{});self.assertEqual(bank._receipts,{})

    def test_merely_similar_guest_canonical_is_not_deleted_or_reset(self):
        bank=VoiceAccumulator();guest=(.994,math.sqrt(1-.994**2),0.)
        source=item(guest,1);sid=bank.observe_single(source,'guest',0,1500)[0]['speaker_id']
        before=copy.deepcopy(bank.view());audio=bytes(bank._voices[sid].pcm)
        result=bank.forget_owner_reference((1.,0.,0.))
        self.assertEqual(result,{'removed_speaker_ids':[],'reset_speaker_ids':[],'removed_references':0})
        self.assertEqual(bank.view(),before);self.assertEqual(bytes(bank._voices[sid].pcm),audio)
        self.assertEqual(bank.references(sid),(guest,))
        self.assertTrue(bank.link_declared_name(sid,'Guest','guest',source['source_digest']))

    def test_invalid_native_vector_changes_nothing_and_call_clear_revokes_guards(self):
        bank=VoiceAccumulator();source=item(unit(0),1)
        bank.observe_single(source,'guest',0,1500);before=copy.deepcopy(bank.view())
        for bad in (None,(float('nan'),0.),(2.,0.),[]):
            result=bank.forget_owner_reference(bad)
            self.assertEqual(result['removed_speaker_ids'],[]);self.assertEqual(bank.view(),before)
        for i in range(8):bank.forget_owner_reference(unit(i))
        self.assertLessEqual(len(bank._owner_guards),4)
        self.assertEqual(bank._owner_guards[0],unit(0))
        bank.clear();self.assertEqual(bank._owner_guards,[])
        new=bank.observe_single(source,'new_call',0,1500)[0]
        self.assertIsNotNone(new['speaker_id']);self.assertIsNone(new['candidate_id'])


if __name__=='__main__':unittest.main()
