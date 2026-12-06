"""Shared live speech, personal recall and delivery provenance stay independent."""
import json
import time
import unittest

from expression import Replique
import test_interlocuteurs as fixtures
from temps_reel import CALL_CONTEXT


class SharedCall(unittest.TestCase):
    post=fixtures.Handoff.post
    turn=fixtures.Handoff.turn
    known=fixtures.Handoff.known

    def setUp(self):
        fixtures.Handoff.setUp(self)
        self.shared=[]
        original=self.model.expression
        async def capture(*args,**kw):
            self.shared.append(list(CALL_CONTEXT.get()))
            return await original(*args,**kw)
        self.model.expression=capture

    def test_owner_guest_owner_follow_one_attributed_live_thread(self):
        self.known()
        self.turn('Le rendez-vous de cet appel concerne notre atelier mardi matin.',1000)
        guest=self.turn('Je suis TGPT. Je propose vendredi après-midi pour cet atelier.',2000)
        live=self.shared[-1]
        self.assertIn('atelier mardi',str(live))
        self.assertNotIn('contrainte privée',str(live))
        self.assertNotIn('51 euros',str(live))  # Generated earlier but never played.
        self.assertFalse(self.model.sent[-1][2])
        self.turn('Je reviens. Que proposait TGPT pour cet atelier ?',1000)
        live=self.shared[-1]
        contribution=next(r for r in live if 'vendredi après-midi' in r['text'])
        self.assertEqual(contribution['speaker_id'],guest['speaker_id'])
        self.assertEqual(contribution['label'],'Tgpt')
        self.assertEqual(self.model.speakers[-1]['memory_scope'],'person/private')

    def test_only_registered_and_played_assistant_text_is_shared(self):
        original=self.model.expression
        async def answer(*a,**kw):return Replique('Une proposition de rendez-vous réellement lue.','pose')
        self.model.expression=answer
        r=self.turn('Bonjour je peux parler de cet atelier.',1000,ms=3600)
        self.model.expression=original
        self.turn('Je suis Alice, je prends le relais.',2000)
        self.assertNotIn('réellement lue',str(self.shared[-1]))
        self.assertFalse(self.post('delivered',call_id=self.cid,segment_id='invented').json()['ok'])
        self.assertTrue(self.post('delivered',call_id=self.cid,segment_id=r['segment_id']).json()['ok'])
        self.assertFalse(self.post('delivered',call_id=self.cid,segment_id=r['segment_id']).json()['ok'])
        self.turn('Je continue sur le rendez-vous.',2000)
        self.assertEqual(sum('réellement lue' in row['text'] for row in self.shared[-1]),1)

    def test_interrupted_reply_is_not_claimed_as_spoken(self):
        self.known();r=self.turn('Une question concernant la lumière.',1000)
        self.post('interrupt',call_id=self.cid,turn_id=str(self.i)).raise_for_status()
        self.assertFalse(self.post('delivered',call_id=self.cid,segment_id=r['segment_id']).json()['ok'])
        self.turn('Je suis Alice, je reprends la conversation.',2000)
        self.assertTrue(any('question concernant la lumière' in x['text'] for x in self.shared[-1]))
        self.assertFalse(any(x['role']=='assistant' for x in self.shared[-1]))

    def test_live_continuation_does_not_wait_for_pending_recall(self):
        self.turn('Je suis TGPT, je propose vendredi pour notre atelier.',2000)
        self.mem.pause=True;self.mem.started.clear()
        started=time.perf_counter()
        try:
            r=self.turn('Je reprends le fil.',1000,ms=3600)
            self.assertLess(time.perf_counter()-started,1)
            self.assertEqual(r['identity'],'owner')
            self.assertTrue(self.mem.started.wait(.3))
            self.assertFalse(self.mem.finished.is_set())
            self.assertIn('vendredi',str(self.shared[-1]))
            self.assertFalse(self.model.sent[-1][2])
        finally:self.mem.release.set()

    def test_trace_has_no_dialogue_or_memory_and_survives_speaker_changes(self):
        self.known();self.turn('SECRET_SPEECH_DO_NOT_LOG pour cet atelier.',1000)
        self.turn('Je suis Alice.',2000)
        trace=self.client.get('/api/trace',params={'call_id':self.cid})
        self.assertEqual(trace.status_code,200)
        text=trace.text
        for secret in ['SECRET_SPEECH_DO_NOT_LOG','contrainte privée','51 euros',self.cid]:
            self.assertNotIn(secret,text)
        epochs={r.get('epoch') for r in trace.json()['events']}
        self.assertGreaterEqual(len(epochs),2)
        self.assertEqual(self.client.get('/api/trace',params={'call_id':'other'}).status_code,404)

    def test_hangup_clears_the_shared_spoken_context(self):
        self.known();self.turn('Je suis TGPT. Un sujet de cet appel seulement.',2000)
        self.post('hangup',call_id=self.cid,callback=False)
        self.assertEqual(self.client.get('/api/supervision').json()['call_context']['events'],0)


if __name__=='__main__':unittest.main()
