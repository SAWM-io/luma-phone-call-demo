"""Per-speaker call threads quote heard speech without inventing personal facts."""
import unittest
from contexte_appel import FilAppel

class Threads(unittest.TestCase):
 def test_older_speaker_topic_survives_global_window_trimming(self):
  fil=FilAppel(max_events=2)
  fil.user('1','speaker_live_alice','Alice','Je propose un budget de 80 euros pour le Luxembourg.')
  for i in range(5):fil.user('b'+str(i),'speaker_live_bob','Bob','Je parle du calendrier de la terrasse.')
  self.assertNotIn('Luxembourg',str(fil.context()))
  alice=next(x for x in fil.threads('budget Luxembourg') if x['label']=='Alice')
  self.assertIn('80 euros',str(alice['quotes']));self.assertTrue(alice['provisional'])
  self.assertNotIn('terrasse',str(alice['quotes']))
 def test_declared_name_retags_only_the_same_temporary_speaker(self):
  fil=FilAppel();fil.user('a','speaker_live_a','Voix A','Mon sujet est le contrat.')
  fil.user('b','speaker_live_b','Voix B','Mon sujet est le calendrier.')
  self.assertEqual(fil.name_speaker('speaker_live_a','ChatGPT'),['a'])
  self.assertEqual(fil.context()[0]['label'],'ChatGPT');self.assertEqual(fil.context()[1]['label'],'Voix B')
  self.assertFalse(fil.context()[0]['verified'])
  self.assertEqual(fil.name_speaker('owner','Quelqu’un'),[])
 def test_only_heard_and_played_events_reach_nonblocking_observer(self):
  fil=FilAppel();events=[];fil.on_event=events.append
  fil.user('a','speaker_live_a','Alice','Je vous écoute.')
  token=fil.propose('a','Une réponse pas encore lue.')
  self.assertEqual(len(events),1)
  fil.delivered(token);self.assertEqual(events[-1]['delivery'],'played')
  fil.on_event=lambda row:(_ for _ in ()).throw(OSError('offline'))
  self.assertTrue(fil.user('b','speaker_live_b','Bob','Une autre idée.'))
 def test_exact_late_retag_updates_the_correct_thread(self):
  fil=FilAppel();fil.user('a','unknown','Voix non attribuée','Je reprends mon sujet.')
  self.assertTrue(fil.relabel_user('a','owner','Camille',verified=True))
  thread=fil.threads()[0];self.assertEqual(thread['speaker_id'],'owner');self.assertFalse(thread['provisional'])
 def test_threads_are_bounded_clearable_and_do_not_accept_private_evidence(self):
  fil=FilAppel()
  for i in range(30):fil.user(str(i),'speaker_live_a','Alice','Question '+str(i))
  self.assertEqual(len(fil.threads(max_quotes=100)[0]['quotes']),24)
  self.assertEqual(fil.threads(max_speakers=0),[])
  fil.clear();self.assertEqual(fil.threads(),[])

if __name__=='__main__':unittest.main()
