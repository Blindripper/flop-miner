import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import miner_runtime as runtime
import model_offload as offload
import model_switch


class TestOffload(unittest.TestCase):
    def profile(self,root):
        (root/'qwen4b-offload').mkdir()
        (root/'qwen4b-offload/service.py').write_text('tested backend')
        (root/'docker-compose.offload.yml').write_text('tested overlay')
        v={'MODEL_HASH':offload.MODEL,'TOPLOC_PRECISION':'bf16','MAX_MODEL_LEN':'40960','CPU_OFFLOAD_GB':'3',
            'CPU_OFFLOAD_SERVICE_SHA256':hashlib.sha256(b'tested backend').hexdigest(),
            'CPU_OFFLOAD_COMPOSE_SHA256':hashlib.sha256(b'tested overlay').hexdigest()}
        q={'preflight':{'offload_validated':True,'tokenizer_replay_passed':True},'execution':{'cpu_offload_gb':3,'disable_uva':True,
            'service_sha256':v['CPU_OFFLOAD_SERVICE_SHA256'],'compose_sha256':v['CPU_OFFLOAD_COMPOSE_SHA256']}}
        return v,q

    def test_stock_has_no_overlay_or_offload_health(self):
        self.assertEqual(offload.compose_files({}),[])
        self.assertTrue(offload.health_matches({},{}))
        self.assertFalse(offload.health_matches({'cpu_offload_gb':3},{}))
        self.assertTrue(set(offload.FIELDS).issubset(model_switch.FIELDS))

    def test_untested_values_and_dangling_hashes_are_rejected(self):
        for value in ('2','4','nan','../3','-1'):
            with self.assertRaises(RuntimeError):offload.enabled({'CPU_OFFLOAD_GB':value})
        with self.assertRaises(RuntimeError):offload.validate({'CPU_OFFLOAD_SERVICE_SHA256':'hash'}, {})

    @unittest.skipIf(os.name=='nt','Linux file ownership')
    def test_certificate_binds_model_context_precision_and_files(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(runtime,'ROOT',Path(directory)):
            root=Path(directory);values,certificate=self.profile(root)
            offload.validate(values,certificate)
            for change in ({'MODEL_HASH':'other'},{'TOPLOC_PRECISION':'fp8'},{'MAX_MODEL_LEN':'8192'}):
                with self.assertRaises(RuntimeError):offload.validate({**values,**change},certificate)
            for relative in ('qwen4b-offload/service.py','docker-compose.offload.yml'):
                path=root/relative;original=path.read_bytes();path.write_bytes(b'changed')
                with self.assertRaises(RuntimeError):offload.validate(values,certificate)
                path.write_bytes(original)
            altered={**certificate,'preflight':{'offload_validated':False}}
            with self.assertRaises(RuntimeError):offload.validate(values,altered)
            altered={**certificate,'preflight':{'offload_validated':True,'tokenizer_replay_passed':False}}
            with self.assertRaises(RuntimeError):offload.validate(values,altered)

    @unittest.skipIf(os.name=='nt','Linux file ownership')
    def test_overlay_requires_matching_certificate(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(runtime,'ROOT',Path(directory)):
            values,certificate=self.profile(Path(directory))
            with self.assertRaises(RuntimeError):offload.compose_files(values)
            runtime.persist('qualified-models.json',{'models':{offload.MODEL:certificate}})
            self.assertEqual(offload.compose_files(values),['-f',str(Path(directory)/'docker-compose.offload.yml')])

    def test_health_requires_effective_offload_source_and_wsl_path(self):
        values={'CPU_OFFLOAD_GB':'3','CPU_OFFLOAD_SERVICE_SHA256':'tested'}
        raw={'cpu_offload_gb':3,'offload_service_sha256':'tested','weight_offloading_disable_uva':True}
        self.assertTrue(offload.health_matches(raw,values))
        for change in ({'cpu_offload_gb':0},{'offload_service_sha256':'changed'},{'weight_offloading_disable_uva':False}):
            self.assertFalse(offload.health_matches({**raw,**change},values))


if __name__=='__main__':unittest.main()
