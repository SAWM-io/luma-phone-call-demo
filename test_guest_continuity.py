"""Named guest continuity through slow final embeddings and scoped late callbacks.

All speech, memories and vectors here are synthetic fixtures. No microphone,
provider, Cloud Basira, or persisted biometric is used.
"""
import asyncio
import base64
import math
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from continuite_vocale import ContinuiteVocale
from serveur import Journal, create_app
from temps_reel import CALL_CONTEXT
from test_interlocuteurs import Memories, Model
from test_serveur import NoContinuity


class SilentVoice:
    async def prechauffer(self):pass
    async def close(self):pass


class ControlledVoices(NoContinuity):
    def __init__(self):
        self.vectors = {1000: (1., 0., 0.), 2000: (0., 1., 0.)}
        self.delay_once = {}
        self.gate_once = {}
        self.completed = {}
        self.samples = []
        self.scalar_checks = 0

    def available(self):return True

    async def embed(self, pcm):
        marker = abs(struct.unpack('<h', pcm[:2])[0])
        self.samples.append(marker)
        delay = self.delay_once.pop(marker, 0)
        gate = self.gate_once.pop(marker, None)
        try:
            if delay:await asyncio.sleep(delay)
            if gate:
                while not gate.is_set():await asyncio.sleep(.005)
            value = self.vectors[marker]
            return tuple(value) + (0.,) * (256 - len(value))
        finally:
            self.completed.setdefault(marker, threading.Event()).set()

    score = staticmethod(ContinuiteVocale.score)

    async def check(self, pcm, owner_anchor):
        # This is deliberately the old dangerous owner-only fallback. The fixed
        # pipeline must reuse its final future and never call this shortcut.
        self.scalar_checks += 1
        return self.score(await self.embed(pcm), owner_anchor)


class ObservedModel(Model):
    def __init__(self):super().__init__();self.shared = []
    async def expression(self, *args, **kwargs):
        self.shared.append([dict(row) for row in CALL_CONTEXT.get()])
        return await super().expression(*args, **kwargs)


class GuestContinuity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='luma-guest-continuity-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mem, self.model, self.voices = Memories(), ObservedModel(), ControlledVoices()
        self.mem.profile = 'owner'
        Journal(self.root).save('owner', 'prior', 'private',
                                'PRIVATE_OWNER_FIXTURE : un dossier antérieur privé.', 'Une réponse privée.')
        async def no_tools(_self, _text):return []
        tools = patch('serveur.Recherche.run', new=no_tools)
        tools.start();self.addCleanup(tools.stop)
        self.client = TestClient(create_app(self.root, self.mem, self.model,
                                           continuity=self.voices, voice=SilentVoice()),
                                 base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__, None, None, None)
        self.serial = 0
        self.new_call()

    def post(self, path, **body):
        return self.client.post('/api/'+path, json=body, headers={'X-Appel-Local':'1'})

    def new_call(self):
        self.cid = self.post('start').json()['call_id']
        self.post('answer', call_id=self.cid, consent=False).raise_for_status()

    def turn(self, text, marker=1000, ms=1400):
        self.serial += 1
        self.model.words = text
        self.last_tid = str(self.serial)
        pcm = struct.pack('<h', marker) * (16 * ms)
        r = self.post('dialogue', call_id=self.cid, turn_id=self.last_tid,
                      audio=base64.b64encode(pcm).decode())
        r.raise_for_status()
        return r.json()

    def known_owner(self):
        self.assertEqual(self.turn('Bonjour, nous pouvons reprendre notre échange.', ms=3600)['identity'], 'owner')
        self.client.portal.call(asyncio.sleep, .01)

    def await_embedding(self, marker):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.voices.completed.get(marker, threading.Event()).is_set():break
            time.sleep(.005)
        else:self.fail('The controlled embedding did not finish.')
        # Finish the future callback and its local validation on the app loop.
        self.client.portal.call(asyncio.sleep, .025)

    def assert_guest_metadata(self, name='ChatGPT'):
        self.assertEqual(self.model.speakers[-1]['recognition'], 'local_guest')
        self.assertEqual(self.model.speakers[-1]['declared_name'], name)
        self.assertIsNone(self.model.speakers[-1]['verified_name'])
        self.assertEqual(self.model.speakers[-1]['memory_scope'], 'call/speaker/temporary')
        self.assertFalse(self.model.sent[-1][2])
        self.assertNotIn('PRIVATE_OWNER_FIXTURE', str(self.model.sent[-1][0]))

    def test_slow_introduction_keeps_its_name_on_the_next_guest_turn(self):
        self.known_owner()
        self.voices.delay_once[2000] = .4
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        self.assertEqual(first['speaker_name'], 'ChatGPT')
        self.await_embedding(2000)
        second = self.turn('Je continue le passage de relais.', 2000)
        self.assertEqual(second['identity'], 'guest')
        self.assertEqual(second['speaker_id'], first['speaker_id'])
        self.assertEqual(second['speaker_name'], 'ChatGPT')
        self.assert_guest_metadata()
        native_before = len(self.mem.compares)
        reads_before, writes_before = len(self.mem.reads), len(self.mem.writes)
        long_turn = self.turn('Je continue maintenant la même conversation sans changer d’interlocuteur.', 2000, ms=3600)
        self.assertEqual(long_turn['speaker_id'], first['speaker_id'])
        self.assertEqual(long_turn['speaker_name'], 'ChatGPT')
        self.assert_guest_metadata()
        self.client.portal.call(asyncio.sleep, .01)
        self.assertEqual(len(self.mem.compares), native_before)
        self.assertEqual((len(self.mem.reads), len(self.mem.writes)), (reads_before, writes_before))
        self.assertEqual(self.voices.scalar_checks, 0)
        self.assertEqual(self.voices.samples.count(2000), 3)

    def test_weak_guest_continuity_cannot_accumulate_pcm_for_native_owner_lookup(self):
        # A registered owner exists, but this call has no verified owner anchor.
        # Guest continuity at .67 is useful for dialogue, not strong enough to
        # concatenate this new PCM with the guest's earlier native-check sample.
        self.voices.vectors[2100] = (math.sqrt(1-.67**2), .67, 0.)
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000, ms=900)
        self.assertEqual(first['identity'], 'guest')
        self.assertEqual(first['speaker_name'], 'ChatGPT')
        self.client.portal.call(asyncio.sleep, .01)
        before = (len(self.mem.compares), len(self.mem.adds), len(self.mem.reads), len(self.mem.writes))
        self.assertEqual(before[0], 0)
        second = self.turn('Je poursuis mon explication avec la même conversation.', 2100, ms=2400)
        self.client.portal.call(asyncio.sleep, .01)
        self.assertEqual(second['identity'], 'guest')
        self.assertEqual(second['speaker_id'], first['speaker_id'])
        self.assertEqual(second['speaker_name'], 'ChatGPT')
        self.assertAlmostEqual(second['voice_tracking']['best_score'], .67, places=4)
        self.assertIsNone(second['voice_tracking']['owner_score'])
        self.assert_guest_metadata()
        # 900 + 2400 ms would cross the 3-second native gate if weak PCM were
        # admitted. It must neither call identify/enroll nor open owner history.
        self.assertEqual((len(self.mem.compares), len(self.mem.adds), len(self.mem.reads), len(self.mem.writes)), before)
        self.assertEqual(self.voices.scalar_checks, 0)

    def test_slow_near_owner_voice_uses_all_candidates_not_the_owner_shortcut(self):
        self.voices.vectors[2000] = (.6, .8, 0.)
        self.voices.vectors[2100] = (.72, .63, math.sqrt(1-.72**2-.63**2))
        self.known_owner()
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        self.voices.delay_once[2100] = .4
        r = self.turn('Je poursuis mon explication.', 2100)
        self.assertNotEqual(r['identity'], 'owner')
        self.assertFalse(self.model.sent[-1][2])
        self.await_embedding(2100)
        matched = self.turn('Je continue avec la même voix.', 2100)
        self.assertEqual(matched['identity'], 'guest')
        self.assertEqual(matched['speaker_id'], first['speaker_id'])
        self.assert_guest_metadata()
        self.assertEqual(self.voices.scalar_checks, 0)

    def test_late_intro_binds_only_its_guest_after_the_owner_has_returned(self):
        self.known_owner()
        gate = threading.Event();self.addCleanup(gate.set)
        self.voices.gate_once[2000] = gate
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        guest_tid = self.last_tid
        owner = self.turn('Je suis de retour et je reprends mon dossier.', 1000)
        self.assertEqual(owner['identity'], 'owner')
        calls = len(self.model.sent)
        gate.set();self.await_embedding(2000)
        state = self.client.get('/api/supervision').json()['call']
        self.assertEqual(state['identity'], 'owner')
        self.assertEqual(state['speaker_id'], 'owner')
        self.assertEqual(len(self.model.sent), calls)
        self.turn('Je continue le fil.', 1000)
        original = next(row for row in self.model.shared[-1] if row['turn_id'] == guest_tid and row['role'] == 'user')
        self.assertEqual(original['speaker_id'], first['speaker_id'])
        self.assertEqual(original['label'], 'ChatGPT')
        self.assertFalse(original['verified'])
        returned = self.turn('Je reviens avec ma question.', 2000)
        self.assertEqual(returned['speaker_id'], first['speaker_id'])
        self.assert_guest_metadata()

    def test_old_call_late_embedding_cannot_recreate_guests_in_a_new_call(self):
        self.known_owner()
        gate = threading.Event();self.addCleanup(gate.set)
        self.voices.gate_once[2000] = gate
        self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        previous = self.cid
        self.post('hangup', call_id=previous, callback=False).raise_for_status()
        self.new_call();self.assertNotEqual(self.cid, previous)
        gate.set();self.await_embedding(2000)
        state = self.client.get('/api/supervision').json()['call']
        self.assertEqual(state['id'], self.cid)
        self.assertEqual(state['identity'], 'pending')
        self.assertEqual(state['speakers'], [])
        r = self.turn('Je reprends la conversation.', 2000)
        self.assertNotEqual(r.get('speaker_name'), 'ChatGPT')
        self.assertFalse(self.model.sent[-1][2])

    def test_late_owner_like_declared_guest_stays_private_until_a_real_handoff(self):
        self.known_owner()
        self.voices.vectors[2100] = self.voices.vectors[1000]
        gate = threading.Event();self.addCleanup(gate.set)
        self.voices.gate_once[2100] = gate
        first = self.turn('Non, je m’appelle Alice.', 2100)
        self.assertEqual(first['identity'], 'guest')
        calls = len(self.model.sent)
        gate.set();self.await_embedding(2100)
        state = self.client.get('/api/supervision').json()['call']
        self.assertEqual(state['identity'], 'guest')
        self.assertEqual(state['speaker_id'], first['speaker_id'])
        self.assertEqual(len(self.model.sent), calls)
        same_voice = self.turn('Je continue cet échange avec ce nom.', 2100)
        self.assertEqual(same_voice['identity'], 'guest')
        self.assertEqual(same_voice['speaker_id'], first['speaker_id'])
        self.assertFalse(self.model.sent[-1][2])
        # A later real other voice followed by the owner is a new piece of evidence,
        # unlike silently using the delayed Alice turn to open owner memories.
        self.turn('Je suis TGPT, je prends le relais.', 2000)
        self.assertEqual(self.turn('Je suis de retour.', 1000)['identity'], 'owner')

    def test_late_unknown_audio_relabels_only_its_shared_row_as_the_known_guest(self):
        self.known_owner()
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        self.voices.vectors[2100] = self.voices.vectors[2000]
        gate = threading.Event();self.addCleanup(gate.set)
        self.voices.gate_once[2100] = gate
        unknown = self.turn('Une question dont la voix reste momentanément non attribuée.', 2100)
        unknown_tid = self.last_tid
        self.assertNotEqual(unknown['identity'], 'owner')
        owner = self.turn('Je suis de retour et je continue mon dossier.', 1000)
        self.assertEqual(owner['identity'], 'owner')
        model_calls = len(self.model.sent)
        gate.set();self.await_embedding(2100)
        supervision = self.client.get('/api/supervision').json()
        self.assertEqual(supervision['call']['identity'], 'owner')
        self.assertEqual(supervision['call']['speaker_id'], 'owner')
        self.assertEqual(len(self.model.sent), model_calls)
        correction = next(row for row in supervision['speaker_updates'] if row['turn_id'] == unknown_tid)
        self.assertEqual(correction['speaker_id'], first['speaker_id'])
        self.assertEqual(correction['name'], 'ChatGPT')
        self.assertFalse(correction['verified'])
        self.assertEqual(correction['source'], 'local_full_utterance')
        self.assertEqual(correction['recognition'], 'local_guest')
        self.turn('Je poursuis notre discussion.', 1000)
        row = next(r for r in self.model.shared[-1] if r['turn_id'] == unknown_tid and r['role'] == 'user')
        self.assertEqual(row['speaker_id'], first['speaker_id'])
        self.assertEqual(row['label'], 'ChatGPT')
        self.assertFalse(row['verified'])
        self.assertEqual(row['recognition'], 'local_guest')

    def test_long_clip_prefix_embedding_cannot_relabel_the_full_shared_utterance(self):
        self.known_owner()
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        self.voices.vectors[2100] = self.voices.vectors[2000]
        gate = threading.Event();self.addCleanup(gate.set)
        self.voices.gate_once[2100] = gate
        self.serial += 1
        unknown_tid = self.last_tid = str(self.serial)
        self.model.words = 'Une longue intervention dont le début ne prouve pas qui parle à la fin.'
        # A real embedding reads at most twelve seconds. Here that prefix resembles
        # the named guest, but the complete thirteen-second take changes voice.
        pcm = struct.pack('<h', 2100) * (12000 * 16) + struct.pack('<h', 1000) * (1000 * 16)
        response = self.post('dialogue', call_id=self.cid, turn_id=unknown_tid,
                             audio=base64.b64encode(pcm).decode())
        response.raise_for_status()
        self.assertNotEqual(response.json()['identity'], 'owner')
        self.assertFalse(self.model.sent[-1][2])
        owner = self.turn('Je suis de retour et je continue mon dossier.', 1000)
        self.assertEqual(owner['identity'], 'owner')
        model_calls = len(self.model.sent)
        gate.set();self.await_embedding(2100)
        supervision = self.client.get('/api/supervision').json()
        self.assertEqual(supervision['call']['identity'], 'owner')
        self.assertEqual(supervision['call']['speaker_id'], 'owner')
        self.assertEqual(len(self.model.sent), model_calls)
        self.assertFalse(any(row['turn_id'] == unknown_tid
                             for row in supervision['speaker_updates']))
        self.turn('Je poursuis notre discussion.', 1000)
        row = next(r for r in self.model.shared[-1] if r['turn_id'] == unknown_tid and r['role'] == 'user')
        self.assertNotEqual(row['speaker_id'], first['speaker_id'])
        self.assertNotEqual(row['label'], 'ChatGPT')
        self.assertFalse(row['verified'])
        self.assertNotEqual(row.get('recognition'), 'local_guest')

    def test_ambiguous_audio_does_not_create_or_teach_a_guest_world(self):
        self.voices.vectors[2000] = (.6, .8, 0.)
        self.voices.vectors[2200] = (.72, .3975, math.sqrt(1-.72**2-.3975**2))
        self.known_owner()
        first = self.turn('Je m’appelle ChatGPT, je prends le relais.', 2000)
        before = self.client.get('/api/supervision').json()['call']['speakers']
        r = self.turn('AMBIGUOUS_FIXTURE : une préférence non attribuée.', 2200)
        self.assertNotEqual(r['identity'], 'owner')
        self.assertIsNone(r['voice_tracking']['candidate'])
        after = self.client.get('/api/supervision').json()['call']['speakers']
        self.assertEqual([(w['speaker_id'], w.get('turns')) for w in after],
                         [(w['speaker_id'], w.get('turns')) for w in before])
        returned = self.turn('Je reprends ma demande.', 2000)
        self.assertEqual(returned['speaker_id'], first['speaker_id'])
        self.assertNotIn('AMBIGUOUS_FIXTURE', str(self.model.sent[-1][0]))
        self.assert_guest_metadata()


if __name__ == '__main__':unittest.main()
