"""Clean-preview scheduling and private cache scopes, without any real providers."""
import asyncio
import inspect
import time
import unittest
from unittest.mock import patch

import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture


class PreviewASR:
    text='Le compresseur industriel utilise quelle alimentation électrique ?'
    def __init__(self,callback):self.callback=callback
    async def start(self):pass
    async def feed(self,data):await self.callback(self.text,False)
    async def finish(self):return self.text
    async def close(self):pass


class PersonalPrefetch(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    open_app=controller.CallMemoryController.open_app
    post=controller.CallMemoryController.post
    new_call=controller.CallMemoryController.new_call
    turn=controller.CallMemoryController.turn
    known_owner=controller.CallMemoryController.known_owner

    def state(self):
        route=next(route for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(route.endpoint).nonlocals['call']

    def prefetch(self):
        route=next(route for route in self.client.app.routes if route.path=='/api/audio')
        return inspect.getclosurevars(route.endpoint).nonlocals['start_personal_prefetch']

    def ready_owner(self):
        self.known_owner();self.client.portal.call(asyncio.sleep,.02)
        def clear_cache():
            c=self.state();c.personal_cache.clear();c.recall_context=None;c.recall_context_at=0
            c.resume_read=None;c.personal_error_at=0
        self.client.portal.call(clear_cache)

    def stamp(self,tid,**changes):
        c=self.state()
        proof={'profile':c.profile,'epoch':c.epoch,'at':time.monotonic(),'candidate':'owner','clean':True}
        proof.update(changes);c.safe_owner_preview[tid]=proof

    def test_clean_owner_preview_with_overlap_starts_recall_before_final_without_private_exposure(self):
        self.ready_owner();self.mem.started.clear();self.mem.finished.clear()
        self.mem.pause=True;self.mem.release.clear();self.addCleanup(self.mem.release.set)
        count=len(self.model.calls);tid='clean_owner_preview'
        def prepare():
            self.stamp(tid);self.state().verified_turn=False
        self.client.portal.call(prepare)
        with patch('serveur.TranscriptionFlux',PreviewASR):
            with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                    headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid});ws.send_bytes(fixture.audio(1000,800))
                self.assertTrue(self.mem.started.wait(1));self.assertEqual(len(self.model.calls),count)
                fn=self.prefetch();cache=inspect.getclosurevars(fn).nonlocals['cached_personal_context']
                self.assertIsNone(self.client.portal.call(lambda:cache(self.state(),PreviewASR.text)))
                self.assertFalse(self.mem.finished.is_set());self.mem.release.set()
                self.assertTrue(self.mem.finished.wait(1));ws.send_json({'type':'end'})
        self.client.portal.call(asyncio.sleep,.02)
        before=len(self.mem.reads);self.model.words[1000]=PreviewASR.text
        result=self.turn(fixture.audio(1000,1400))
        self.assertEqual(result['identity'],'owner');self.assertEqual(len(self.mem.reads),before)
        self.assertIn(self.mem.excerpt,self.model.calls[-1]['memories'])

    def test_identity_alone_stale_epoch_and_nonclean_preview_cannot_schedule_private_read(self):
        self.ready_owner();before=len(self.mem.reads);fn=self.prefetch();tid='guard'
        def attempt(changes):
            self.stamp(tid,**changes);return fn(self.state(),tid,PreviewASR.text)
        self.assertFalse(self.client.portal.call(lambda:fn(self.state(),tid,PreviewASR.text)))
        self.assertFalse(self.client.portal.call(attempt,{'clean':False}))
        self.assertFalse(self.client.portal.call(attempt,{'epoch':self.state().epoch-1}))
        self.assertFalse(self.client.portal.call(attempt,{'at':time.monotonic()-6}))
        self.assertFalse(self.client.portal.call(attempt,{'profile':'foreign_fixture'}))
        self.client.portal.call(asyncio.sleep,.02);self.assertEqual(len(self.mem.reads),before)

    def test_handoff_discards_late_preview_result_and_keeps_guest_private_payload_empty(self):
        self.ready_owner();fn=self.prefetch();tid='before_handoff'
        self.mem.pause=True;self.mem.release.clear();self.mem.started.clear();self.addCleanup(self.mem.release.set)
        def begin():self.stamp(tid);return fn(self.state(),tid,PreviewASR.text)
        self.assertTrue(self.client.portal.call(begin));self.assertTrue(self.mem.started.wait(1))
        self.model.words[2000]='Je m’appelle Alice et je prends le relais.'
        guest=self.turn(fixture.audio(2000,1400));self.assertEqual(guest['identity'],'guest')
        self.mem.release.set();self.client.portal.call(asyncio.sleep,.03)
        self.assertEqual(self.model.calls[-1]['memories'],[])
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.model.calls[-1]))
        self.assertIsNone(self.client.portal.call(lambda:self.state().recall_context))
        self.assertEqual(self.client.portal.call(lambda:len(self.state().personal_reads)),0)

    def test_same_topic_more_than_four_turns_reuses_private_cache_without_new_search(self):
        self.known_owner();self.client.portal.call(asyncio.sleep,.02)
        reads=len(self.mem.reads)
        for _ in range(7):
            self.model.words[1000]='On continue sur ce même dossier.'
            self.turn(fixture.audio(1000,1400))
            self.assertIn(self.mem.excerpt,self.model.calls[-1]['memories'])
        self.assertEqual(len(self.mem.reads),reads)

    def test_explicit_relative_history_refreshes_native_read_despite_shared_topic_cache(self):
        self.known_owner();self.client.portal.call(asyncio.sleep,.02);reads=len(self.mem.reads)
        self.model.words[1000]='Il y a deux jours, que disait-on sur le budget de ce dossier ?'
        result=self.turn(fixture.audio(1000,1400))
        self.assertEqual(result['identity'],'owner');self.assertEqual(len(self.mem.reads),reads+1)
        self.assertIn('deux jours',self.mem.reads[-1])
        self.assertIn(self.mem.excerpt,self.model.calls[-1]['memories'])

    def test_quick_preview_cannot_accidentally_request_deep_history_from_trigger_words(self):
        from temps_reel import MemoryRouter
        from contexte_appel import historical_request
        self.ready_owner();tid='quick_current_topic'
        def start():
            self.stamp(tid)
            return self.prefetch()(self.state(),tid,'Quel budget avais-je retenu hier pour le dossier Luxembourg ?')
        self.assertTrue(self.client.portal.call(start));self.client.portal.call(asyncio.sleep,.03)
        query=self.mem.reads[-1]
        self.assertIn('luxembourg',query)
        self.assertFalse(MemoryRouter.explicit(query));self.assertFalse(historical_request(query))


if __name__=='__main__':unittest.main()
