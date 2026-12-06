"""Synthetic tiny artifacts only: no external network calls or real model writes."""
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import installer_chevauchement as installer


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Response(io.BytesIO):
    def __init__(self, data, url, declared=None):
        super().__init__(data)
        self.url = url
        self.headers = {'Content-Length': str(len(data)) if declared is None else declared}
    def geturl(self):
        return self.url


class Installer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.target = self.root/'assets'
        self.detector = b'synthetic segmentation ONNX'
        self.separator = b'synthetic separation ONNX'
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.card_data = {'segmentation.README.md': b'synthetic detector card',
                          'separation.README.md': b'synthetic separation card'}
        card_pins = {name: (installer.MODEL_CARDS[name][0],len(data),sha(data))
                     for name,data in self.card_data.items()}
        self.resources = {installer.DETECTOR_URL:self.detector,
                          installer.SEPARATOR_URL:self.separator,
                          **{card_pins[n][0]:data for n,data in self.card_data.items()}}
        for key,value in {'DETECTOR_SIZE':len(self.detector),'DETECTOR_SHA':sha(self.detector),
                          'SEPARATOR_SIZE':len(self.separator),'SEPARATOR_SHA':sha(self.separator),
                          'MODEL_CARDS':card_pins}.items():
            self.stack.enter_context(patch.object(installer,key,value))
        self.free = installer.MIN_FREE + 1024*1024
        self.stack.enter_context(patch.object(installer.shutil,'disk_usage',side_effect=lambda _:SimpleNamespace(free=self.free)))
        self.requests=[]
        self.stack.enter_context(patch.object(installer.urllib.request,'urlopen',side_effect=self.urlopen))

    def urlopen(self,req,timeout):
        self.requests.append(req.full_url)
        self.assertEqual(timeout,30)
        self.assertTrue(req.full_url.startswith('https://huggingface.co/'))
        data=self.resources[req.full_url]
        return Response(data,req.full_url)

    def install(self):
        return installer.install(self.target,allow_download=True)

    def test_explicit_download_atomic_install_and_offline_verification(self):
        result=self.install()
        self.assertEqual(len(self.requests),4)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode),0o700)
        self.assertEqual(set(p.name for p in self.target.iterdir()),
                         {'segmentation.onnx','separation.onnx','segmentation.README.md','separation.README.md','NOTICE.txt','installation.json'})
        for p in self.target.iterdir():self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
        for name,data in self.card_data.items():self.assertEqual((self.target/name).read_bytes(),data)
        self.assertEqual((self.target/'NOTICE.txt').read_bytes(),installer.NOTICE)
        self.assertIn(b'CC-BY-SA-3.0',installer.NOTICE);self.assertIn(b'CC-BY-SA-4.0',installer.NOTICE)
        self.assertNotIn(b'Live Translator',installer.NOTICE)
        with patch.object(installer.urllib.request,'urlopen',side_effect=AssertionError('no network')):
            self.assertEqual(installer.verify(self.target),result)
            self.assertEqual(installer.install(self.target),result)
        self.assertEqual(list(self.root.glob('.assets.install-*')),[])

    def test_network_opt_in_is_required_for_an_absent_target(self):
        with self.assertRaises(installer.InstallationError):installer.install(self.target)
        self.assertFalse(self.target.exists());self.assertEqual(self.requests,[])

    def test_disk_reserve_failure_occurs_before_network_or_writes(self):
        self.free=installer.MIN_FREE+1
        with patch.object(installer,'_write_private') as write:
            with self.assertRaises(installer.InstallationError):self.install()
        write.assert_not_called();self.assertEqual(self.requests,[])
        self.assertEqual(list(self.root.iterdir()),[])

    def test_download_hash_mismatch_never_creates_a_stage(self):
        self.resources[installer.DETECTOR_URL]=b'x'*len(self.detector)
        with self.assertRaises(installer.InstallationError):self.install()
        self.assertEqual(list(self.root.iterdir()),[])

    def test_announced_size_mismatch_and_stream_overflow_are_rejected(self):
        for declared in ('999999999','not-a-size'):
            with patch.object(installer.urllib.request,'urlopen',return_value=Response(self.detector,installer.DETECTOR_URL,declared)):
                with self.assertRaises(installer.InstallationError):self.install()
        data=self.detector+b'extra'
        with patch.object(installer.urllib.request,'urlopen',return_value=Response(data,installer.DETECTOR_URL,str(installer.DETECTOR_SIZE))):
            with self.assertRaises(installer.InstallationError):self.install()
        self.assertFalse(self.target.exists())

    def test_total_download_budget_is_bounded(self):
        with patch.object(installer,'MAX_DOWNLOAD',sum(map(len,self.resources.values()))-1):
            with self.assertRaises(installer.InstallationError):self.install()
        self.assertFalse(self.target.exists())

    def test_receipt_path_traversal_is_not_used_for_verification(self):
        self.install()
        receipt=self.target/'installation.json';obj=json.loads(receipt.read_text())
        outside=self.root/'outside.onnx';outside.write_bytes(b'outside')
        obj['files']['../outside.onnx']={'size':7,'sha256':sha(b'outside')}
        receipt.write_text(json.dumps(obj))
        with self.assertRaises(installer.InstallationError):installer.verify(self.target)
        self.assertEqual(outside.read_bytes(),b'outside')

    def test_compiled_card_output_name_must_match_the_exact_whitelist(self):
        card=next(iter(installer.MODEL_CARDS.values()))
        with patch.object(installer,'MODEL_CARDS',{'../outside.md':card}):
            with self.assertRaises(installer.InstallationError):self.install()
        self.assertFalse((self.root/'outside.md').exists());self.assertFalse(self.target.exists())

    def test_model_card_hash_mismatch_prevents_any_disk_write(self):
        url=installer.MODEL_CARDS['separation.README.md'][0]
        self.resources[url]=b'x'*len(self.resources[url])
        with self.assertRaises(installer.InstallationError):self.install()
        self.assertFalse(self.target.exists());self.assertEqual(list(self.root.iterdir()),[])

    def test_installed_model_symlinks_are_rejected(self):
        self.install()
        model=self.target/'separation.onnx';model.unlink()
        outside=self.root/'outside.onnx';outside.write_bytes(self.separator)
        model.symlink_to(outside)
        with self.assertRaises(installer.InstallationError):installer.verify(self.target)
        self.assertEqual(outside.read_bytes(),self.separator)

    def test_default_target_matches_the_provider_without_an_environment_override(self):
        self.assertEqual(installer.DEFAULT_TARGET,Path.home()/'Library/Application Support/SAWM/Appel local/overlap')

    def test_staging_io_failure_rolls_back_without_publishing(self):
        original=installer._write_private
        def fail(path,data):
            if path.name=='separation.onnx':raise OSError('synthetic disk failure')
            original(path,data)
        with patch.object(installer,'_write_private',side_effect=fail):
            with self.assertRaises(OSError):self.install()
        self.assertEqual(list(self.root.iterdir()),[])

    def test_final_disk_recheck_rolls_back_and_publish_failure_rolls_back(self):
        with patch.object(installer,'check_space',side_effect=[None,None,installer.InstallationError('reserve')]):
            with self.assertRaises(installer.InstallationError):self.install()
        self.assertEqual(list(self.root.iterdir()),[])
        with patch.object(installer.os,'rename',side_effect=OSError('synthetic publication failure')):
            with self.assertRaises(OSError):self.install()
        self.assertEqual(list(self.root.iterdir()),[])

    def test_existing_unowned_target_is_not_modified(self):
        self.target.mkdir();(self.target/'keep.txt').write_text('keep')
        with self.assertRaises(installer.InstallationError):self.install()
        self.assertEqual((self.target/'keep.txt').read_text(),'keep')
        self.assertEqual(self.requests,[])

    def test_offline_verify_uses_compiled_pins_not_a_tampered_receipt(self):
        self.install()
        model=self.target/'separation.onnx';model.write_bytes(b'z'*model.stat().st_size)
        receipt=self.target/'installation.json';obj=json.loads(receipt.read_text())
        obj['files']['separation.onnx']['sha256']=sha(model.read_bytes());receipt.write_text(json.dumps(obj))
        with self.assertRaises(installer.InstallationError):installer.verify(self.target)

    def test_separate_runtime_directory_is_left_untouched(self):
        self.install();runtime=self.target/'runtime';runtime.mkdir(mode=0o700)
        (runtime/'operator-file').write_text('runtime is separately managed')
        installer.verify(self.target)
        self.assertEqual((runtime/'operator-file').read_text(),'runtime is separately managed')


if __name__=='__main__':unittest.main()
