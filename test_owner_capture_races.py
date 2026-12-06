"""Private continuous replies cannot cross a newly opened, unprocessed utterance."""
import asyncio
from contextlib import contextmanager
import inspect
import threading
import unittest
from unittest.mock import patch

import test_clean_owner_capture as capture_fixture
from test_live_speakers import LiveTranscription


@contextmanager
def isolated_capture():
    case=capture_fixture.CleanOwnerCapture();case.setUp()
    try:yield case
    finally:case.doCleanups()


def call_state(case):
    route=next(route for route in case.client.app.routes if route.path=='/api/start')
    return inspect.getclosurevars(route.endpoint).nonlocals['call']


class OwnerCaptureRaces(unittest.TestCase):
    def test_private_cached_reply_replay_rejects_new_unprocessed_websocket(self):
        with isolated_capture() as case:
            case.clean_owner_proof()
            first=case.post('respond',call_id=case.cid,turn_id='cache_reply')
            first.raise_for_status();self.assertEqual(first.json()['speaker_scope'],'person/private')
            with patch('serveur.TranscriptionFlux',LiveTranscription):
                with case.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                        headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                    ws.send_json({'call_id':case.cid,'turn_id':'unprocessed_new_voice'})
                    case.client.portal.call(asyncio.sleep,.025)
                    replay=case.post('respond',call_id=case.cid,turn_id='cache_reply')
                    self.assertEqual(replay.status_code,409)
                    ws.send_json({'type':'end'})

    def test_new_websocket_during_read_or_generation_cannot_commit_private_answer(self):
        for stage in ('read','model'):
            with self.subTest(stage=stage),isolated_capture() as case:
                case.clean_owner_proof();entered=threading.Event();release=threading.Event()
                if stage=='read':
                    def cold_cache():
                        c=call_state(case);c.personal_cache.clear();c.recall_context=None;c.recall_context_at=0;c.resume_read=None
                    case.client.portal.call(cold_cache)
                    case.mem.pause=True;case.mem.release.clear();case.mem.started.clear()
                    entered=case.mem.started;release=case.mem.release
                    generation=patch.object(case.model,'expression',wraps=case.model.expression)
                else:
                    expression=case.model.expression
                    async def delayed(*args,**kwargs):
                        entered.set()
                        while not release.is_set():await asyncio.sleep(.005)
                        return await expression(*args,**kwargs)
                    generation=patch.object(case.model,'expression',side_effect=delayed)
                responses=[];errors=[]
                def request():
                    try:responses.append(case.post('respond',call_id=case.cid,turn_id='racing_reply'))
                    except BaseException as exc:errors.append(type(exc).__name__)
                worker=threading.Thread(target=request)
                with generation:
                    worker.start()
                    try:
                        self.assertTrue(entered.wait(1))
                        with patch('serveur.TranscriptionFlux',LiveTranscription):
                            with case.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                                    headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                                ws.send_json({'call_id':case.cid,'turn_id':'new_voice_during_'+stage})
                                case.client.portal.call(asyncio.sleep,.025);release.set();worker.join(2)
                                self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
                                self.assertEqual(responses[0].status_code,409)
                                ws.send_json({'type':'end'})
                    finally:release.set();worker.join(2)
                stored=case.journal.run('SELECT say FROM turns WHERE call_id=? AND turn_id=?',(case.cid,'owner_chunk'))
                self.assertTrue(stored);self.assertTrue(all(not row[0] for row in stored))
                if stage=='read':self.assertEqual(case.model.calls,[],'Private generation must not start after a new unprocessed voice.')

    def test_dated_capture_waits_for_history_instead_of_using_current_topic_quick_cache(self):
        with isolated_capture() as case:
            case.known_owner();case.model.calls.clear()
            case.mem.excerpt='QUICK_CURRENT_STATE_SENTINEL'
            case.model.words[1000]='Nous comparons le budget du Luxembourg.'
            case.listen('current_budget');case.client.portal.call(asyncio.sleep,.03)
            self.assertTrue(any(row['context'].get('extraits')==['QUICK_CURRENT_STATE_SENTINEL']
                for row in case.client.portal.call(lambda:list(call_state(case).personal_cache.values()))))
            case.mem.excerpt='DATED_PAST_STATE_SENTINEL';case.mem.pause=True;case.mem.release.clear();case.mem.started.clear()
            case.model.words[1000]='Il y a deux jours, quel était le budget du Luxembourg ?'
            case.listen('past_budget');self.assertTrue(case.mem.started.wait(1))
            responses=[];worker=threading.Thread(target=lambda:responses.append(case.post('respond',call_id=case.cid,turn_id='past_answer')))
            worker.start()
            try:
                case.client.portal.call(asyncio.sleep,.03)
                self.assertTrue(worker.is_alive(),'Dated history cannot use the generic current-state quick cache.')
                self.assertEqual(case.model.calls,[])
            finally:case.mem.release.set();worker.join(2)
            self.assertFalse(worker.is_alive());responses[0].raise_for_status()
            memories=case.model.calls[-1]['memories']
            self.assertIn('DATED_PAST_STATE_SENTINEL',memories)
            self.assertNotIn('QUICK_CURRENT_STATE_SENTINEL',memories)


if __name__=='__main__':unittest.main()
