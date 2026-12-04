"""Vérifie les WAV du moteur installé avec des phrases fictives, sans réseau ni microphone."""
import asyncio
import hashlib
import io
import os
from pathlib import Path
import struct
import unittest
import wave

from voix_luma import HESITATIONS, RUNTIME, TONS, VoixLuma, hesitation


def verifier_wav(data):
    with wave.open(io.BytesIO(data), "rb") as wav:
        assert wav.getparams()[:3] == (1, 2, 24000)
        n = wav.getnframes()
        signal = struct.iter_unpack("<h", wav.readframes(n))
        energie = sum(sample[0] ** 2 for sample in signal) / n
    assert energie ** .5 > 120
    return n / 24000


class ProsodieTest(unittest.TestCase):
    def test_registres_et_distinction_des_phrases(self):
        self.assertEqual(set(TONS), {"chaleureux", "curieux", "enthousiaste", "empathique", "pose", "pensif"})
        self.assertEqual(TONS["chaleureux"].part_bella, .20)
        self.assertEqual(hesitation("  Hmm..."), "Hmm…")
        self.assertEqual(hesitation("  AH OUI... "), "Ah oui…")
        self.assertEqual(hesitation("Une seconde…"), "Une seconde…")
        self.assertIsNone(hesitation("Ah oui, pour le budget."))
        self.assertIsNone(hesitation("Attendez… mon budget a changé."))


@unittest.skipUnless((RUNTIME/"env/bin/python").is_file(), "Le moteur vocal Kokoro est requis")
class SyntheseTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.moteur = VoixLuma()
        self.addAsyncCleanup(self.moteur.close)

    def conserver(self, nom, wav):
        if dossier := os.environ.get("SAWM_ESSAIS_AUDIO"):
            (Path(dossier) / (nom + ".wav")).write_bytes(wav)

    async def test_six_registres_et_hesitations_pendant_une_reponse(self):
        phrase = "Je comprends. Vous préférez une lumière plus douce pour le soir ?"
        await self.moteur.prechauffer()
        self.assertEqual(len(self.moteur._hesitations), len(HESITATIONS))
        async with self.moteur.lock:
            for i, texte in enumerate(HESITATIONS):
                # La lecture d'une hésitation déjà prête ignore une synthèse en cours.
                wav = await asyncio.wait_for(self.moteur.synthese(texte, "pensif"), timeout=.1)
                self.assertTrue(.15 < verifier_wav(wav) < 1.6)
                self.conserver(f"hesitation-{i+1}", wav)
        durées, empreintes = {}, set()
        for ton in TONS:
            wav = await self.moteur.synthese(phrase, ton)
            durées[ton] = verifier_wav(wav)
            empreintes.add(hashlib.sha256(wav).digest())
            self.conserver(ton, wav)
        self.assertEqual(len(empreintes), 6)
        self.assertLess(durées["enthousiaste"], durées["pensif"])
        self.assertEqual(len(self.moteur._hesitations), len(HESITATIONS))

if __name__ == "__main__":
    unittest.main()
