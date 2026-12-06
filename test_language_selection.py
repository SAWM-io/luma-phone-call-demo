"""Language selection reaches audio/model contexts without changing caller scope.

All providers are synthetic fixtures. This verifies context routing and the
deterministic closing, not native ASR accuracy or a real model's compliance.
"""
import asyncio
import base64
import inspect
import unittest

from fastapi.testclient import TestClient
from serveur import create_app
from temps_reel import CALL_LANGUAGE
import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture


class LanguageModel(controller.ThreadModel):
    def __init__(self,events):super().__init__(events);self.asr_languages=[];self.reply_languages=[]
    async def transcribe(self,pcm):
        self.asr_languages.append(CALL_LANGUAGE.get());return await super().transcribe(pcm)
    async def expression(self,*args,**kwargs):
        self.reply_languages.append(CALL_LANGUAGE.get());return await super().expression(*args,**kwargs)


class LanguageVoice(fixture.SilentVoice):
    def __init__(self):self.requests=[]
    async def synthese(self,text,ton):
        self.requests.append((CALL_LANGUAGE.get(),text,ton));return b'RIFFsynthetic_voice_fixture'


class LanguageSelection(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    post=controller.CallMemoryController.post
    new_call=controller.CallMemoryController.new_call
    turn=controller.CallMemoryController.turn

    def open_app(self,shared=True):
        self.model=LanguageModel(self.events);self.voice=LanguageVoice()
        self.client=TestClient(create_app(self.root,self.mem,self.model,continuity=self.voices,
            voice=self.voice,overlap=self.provider,call_memory=self.shared if shared else None),
            base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)

    def state(self):
        endpoint=next(route.endpoint for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(endpoint).nonlocals['call']

    def begin(self,**body):
        result=self.post('start',**body);result.raise_for_status();details=result.json();self.cid=details['call_id']
        self.post('answer',call_id=self.cid,consent=False).raise_for_status()
        return details

    def listen(self,tid,words,marker=1000,ms=1800):
        self.model.words[marker]=words
        result=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(fixture.audio(marker,ms)).decode())
        result.raise_for_status();return result.json()

    def respond(self,tid):
        result=self.post('respond',call_id=self.cid,turn_id=tid);result.raise_for_status();return result.json()

    def owner(self):
        result=self.listen('owner_topic','Le dossier Luxembourg comporte un budget et une condition à examiner.',ms=3600)
        self.client.portal.call(asyncio.sleep,.025)
        self.assertTrue(result['separated_transcripts'][0]['verified'])
        return self.state().dossiers._active

    def test_selected_english_reaches_asr_model_and_synthesized_english_closing(self):
        self.assertEqual(self.begin(language='en')['language'],'en')
        self.assertEqual(self.state().language_source,'explicit_selection')
        heard=self.listen('english_topic','For the Luxembourg project, we should review the budget.',ms=3600)
        self.assertTrue(heard['separated_transcripts'][0]['verified'])
        self.respond('english_answer')
        self.assertEqual(self.model.asr_languages[-1],'en');self.assertEqual(self.model.reply_languages[-1],'en')
        self.listen('english_goodbye','Goodbye.',ms=1400)
        replies=len(self.model.calls);closing=self.respond('closing')
        self.assertEqual(closing['say'],'Very well. Have a good day.')
        self.assertEqual(len(self.model.calls),replies,'A recognized farewell uses the deterministic English closing.')
        audio=self.post('say',call_id=self.cid,text=closing['say'],ton=closing['ton'])
        audio.raise_for_status();self.assertEqual(self.voice.requests[-1][0:2],('en',closing['say']))
        self.assertTrue(all(language=='en' for language in self.model.asr_languages))

    def test_optional_start_defaults_and_invalid_values_do_not_replace_live_call(self):
        self.assertEqual(self.begin()['language'],'fr')
        self.assertEqual(self.begin(language=None)['language'],'fr')
        empty=self.client.post('/api/start',content=b'',headers={'X-Appel-Local':'1','Content-Type':'application/json'})
        empty.raise_for_status();self.cid=empty.json()['call_id']
        self.assertEqual(empty.json()['language'],'fr')
        self.post('answer',call_id=self.cid,consent=False).raise_for_status()
        for value in ('de','English','EN','',1,True,{},[]):
            with self.subTest(value=value):
                result=self.post('start',language=value)
                self.assertEqual(result.status_code,422)
                self.assertEqual(self.client.get('/api/supervision').json()['call']['id'],self.cid)

    def test_spoken_language_requests_keep_owner_profile_speaker_epoch_and_topic(self):
        topic=self.owner();c=self.state();before=(c.profile,c.worlds.active,c.epoch)
        first=self.listen('switch_english','Tu peux parler anglais ?',ms=1400)
        self.assertTrue(first['separated_transcripts'][0]['verified']);self.respond('answer_english')
        self.assertEqual((self.state().profile,self.state().worlds.active,self.state().epoch),before)
        self.assertEqual(self.state().language,'en');self.assertEqual(self.model.reply_languages[-1],'en')
        self.assertEqual(self.state().dossiers._active,topic)
        second=self.listen('switch_french','Could you please answer in French?',ms=1400)
        self.assertTrue(second['separated_transcripts'][0]['verified']);self.respond('answer_french')
        self.assertEqual((self.state().profile,self.state().worlds.active,self.state().epoch),before)
        self.assertEqual(self.state().language,'fr');self.assertEqual(self.model.reply_languages[-1],'fr')
        self.assertEqual(self.state().dossiers._active,topic)
        self.assertEqual(self.model.asr_languages[-2:],['fr','en'])

    def test_guest_language_request_keeps_same_guest_and_shared_topic_without_owner_memories(self):
        self.owner()
        guest=self.listen('alice','Je m’appelle Alice, je continue sur le dossier Luxembourg.',marker=2000,ms=1400)
        self.assertFalse(guest['separated_transcripts'][0]['verified'])
        self.listen('alice_confirmed','Pour le dossier Luxembourg, je propose une nouvelle étape.',marker=2000,ms=1400)
        topic=self.state().dossiers._active
        key=self.state().worlds.active;before=(self.state().profile,key,self.state().epoch)
        self.assertTrue(key,'This continuity test first needs an established guest voice.')
        self.listen('alice_english','Est-ce que tu peux me répondre en anglais ?',marker=2000,ms=1400)
        self.assertEqual((self.state().profile,self.state().worlds.active,self.state().epoch),before)
        self.assertEqual(self.state().language,'en');self.assertEqual(self.state().name,'Alice')
        self.assertEqual(self.state().dossiers._active,topic)
        self.respond('alice_reply');call=self.model.calls[-1]
        self.assertEqual(self.model.reply_languages[-1],'en')
        self.assertEqual((call['history'],call['memories']),([],[]))
        self.assertIsNone(call['speaker']['verified_name'])

    def test_callback_keeps_selected_english_and_only_explicit_selection_overrides_it(self):
        self.begin(language='en');self.listen('public','We are reviewing the Luxembourg budget.',marker=2000,ms=1400)
        original=self.state().conversation_id
        for body,expected in (({},'en'),({'language':None},'en'),({'language':'fr'},'fr')):
            self.post('hangup',call_id=self.cid,callback=True).raise_for_status()
            details=self.begin(**body)
            self.assertTrue(details['shared_continuation']);self.assertEqual(details['conversation_id'],original)
            self.assertEqual(details['language'],expected)
            self.assertEqual(self.state().language_source,'explicit_selection')
            self.assertTrue(any(row['text']=='We are reviewing the Luxembourg budget.' for row in self.state().fil.context()))
            self.assertEqual(self.state().identity,'pending')

    def test_explicit_english_selection_is_not_reset_by_a_french_greeting(self):
        self.begin(language='en')
        self.listen('greeting','Bonjour, comment ça va ?',marker=2000,ms=1400)
        self.respond('reply')
        self.assertEqual(self.state().language,'en')
        self.assertEqual(self.model.asr_languages[-1],'en');self.assertEqual(self.model.reply_languages[-1],'en')


if __name__=='__main__':unittest.main()
