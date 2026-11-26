import unittest
from unittest.mock import patch
import model_qualification as qualification


class TestModelQualification(unittest.TestCase):
    def test_full_context_memory_floor_rejects_7b_without_guessing(self):
        config={'model_type':'qwen2','num_hidden_layers':28,'num_attention_heads':28,'num_key_value_heads':4,'hidden_size':3584}
        result=qualification.memory_floor(config,15231233024,40960)
        self.assertEqual(result['kv_bytes'],2348810240)
        self.assertGreater(result['lower_bound_mib'],16303)
        self.assertGreater(qualification.memory_floor(config,15231233024,32768)['lower_bound_mib'],16303)

    def test_actual_kv_failure_is_reported_without_changing_context(self):
        error='To serve at least one request (40960), (5.62 GiB KV cache is needed, which is larger than the available KV cache memory (3.45 GiB).'
        detail=qualification.memory_failure(error,40960)
        self.assertIn('5.62 GiB',detail);self.assertIn('3.45 GiB',detail)
        self.assertIn('Context remains unchanged',detail)

    def test_remote_code_and_unreviewed_quantization_are_refused(self):
        for config in [{'auto_map':{'A':'remote'}},{'quantization_config':{'bits':4}},{'model_type':'unknown'}]:
            with self.assertRaises(ValueError):qualification.memory_floor(config,1000,40960)

    def test_health_does_not_accept_reduced_profile_or_wrong_root(self):
        model={'hash':'0x'+'a'*64};profile={'policy_hash':'0x'+'b'*64,'context':40960}
        good={'ok':True,'model_identity':'measured','model_hash':'a'*64,'decode_policy_hash':'b'*64,'precision':'bf16','serving_profile':{'max_model_len':40960}}
        self.assertTrue(qualification.check_health(good,model,profile))
        for delta in [{'model_hash':'c'*64},{'precision':'int4'},{'serving_profile':{'max_model_len':8192}},{'model_identity':'name'}]:
            self.assertFalse(qualification.check_health({**good,**delta},model,profile))


if __name__=='__main__':unittest.main()
