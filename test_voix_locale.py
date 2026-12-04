"""Locuteurs synthétiques exclusivement, fichiers audio et empreintes temporaires."""
from pathlib import Path
import json
import os
import stat
import subprocess
import tempfile
import unittest
from voix_locale import VoixLocale, SignalInsuffisant, MODEL_SHA256, THRESHOLD

def phrase(folder, serial, voice, words):
    wav=Path(folder)/(str(serial)+".aiff")
    subprocess.run(["/usr/bin/say","-v",voice,"-r","155","-o",str(wav),words],check=True)
    return subprocess.check_output(["ffmpeg","-nostdin","-v","error",
        "-i",str(wav),"-ac","1","-ar","16000","-f","s16le","pipe:1"])

class VerificationTest(unittest.TestCase):
    def test_locuteurs_synthetiques(self):
        with tempfile.TemporaryDirectory(prefix="sawm-test-locuteur-") as tmp:
            root=Path(tmp)/"profil"
            v=VoixLocale(root)
            self.assertTrue(v.ready())
            self.assertFalse(v.enrolled())
            self.assertFalse(root.exists())
            ref=phrase(tmp,1,"Thomas","Je consulte la présentation avant de choisir les articles que je souhaite essayer.")
            challenge="Après une courte pause, je reprends la conversation depuis mon bureau."
            same=phrase(tmp,2,"Thomas",challenge)
            other=phrase(tmp,3,"Amélie",challenge)
            self.assertFalse(v.identify(same))
            with self.assertRaises(SignalInsuffisant):v.enroll(bytes(128000))
            v.enroll(ref)
            self.assertTrue(v.enrolled())
            self.assertEqual(stat.S_IMODE(v.file.stat().st_mode),0o600)
            self.assertEqual(stat.S_IMODE(root.stat().st_mode),0o700)
            good=v.score(same);bad=v.score(other)
            self.assertTrue(v.identify(same))
            self.assertFalse(v.identify(other))
            saved=v.file.read_bytes()
            with self.assertRaises(SignalInsuffisant):v.enroll(other)
            self.assertEqual(saved,v.file.read_bytes())
            v.forget();self.assertFalse(v.enrolled())
            receipt={"modele":"WeSpeaker ResNet34 VoxCeleb LM-CMN","sha256":MODEL_SHA256,
                "seuil":THRESHOLD,"score_meme_voix_phrases_distinctes":round(good,5),
                "score_autre_voix_meme_phrase":round(bad,5),"voix_de_synthese":["Thomas","Amélie"],"audio_reseau":False,
                "reconnaissance_correcte":True,"autre_voix_refusee":True,"silence_refuse":True,
                "oubli_verifie":True,"permissions":"0600"}
            if os.getenv("SAWM_ECRIRE_RECU_VOIX")=="1":
                (Path(__file__).parent/"verification-voix-locale.json").write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+"\n")
            print(json.dumps(receipt,ensure_ascii=False))
if __name__=="__main__":unittest.main()
