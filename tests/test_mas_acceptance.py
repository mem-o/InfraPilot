"""Acceptance-runner contract, independent oracles and no-network authorization gate."""
from copy import deepcopy
import importlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
CASES=json.loads((ROOT/'tests/fixtures/mas/cases.json').read_text())['cases']


class AcceptanceTests(unittest.TestCase):
    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('tools.evaluate_mas'),'T17 acceptance runner is missing')
        return importlib.import_module('tools.evaluate_mas')

    def case(self,scenario):
        return deepcopy(next(c for c in CASES if c['scenario']==scenario))

    def run_case(self,scenario,**kwargs):
        with tempfile.TemporaryDirectory() as directory, patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden')):
            return self.api().run_case(self.case(scenario),mode='mock',output_dir=Path(directory),**kwargs)

    def test_query_uses_native_tools_and_independent_expected_values(self):
        result=self.run_case('query')
        self.assertEqual(result['status'],'passed',result)
        self.assertEqual(result['observed'],{'count':2,'sum':4.0,'mean':2.0})
        self.assertTrue(result['business_unchanged']); self.assertEqual(result['live_http_calls'],0)
        self.assertEqual(result['native_tool_pairs'],1)
        for field in ('case_id','commit','mode','model','request_ids','usage','latency','data_hash','sources','artifacts','failure_reason'):
            self.assertIn(field,result)

    def test_domain_calculation_prediction_and_maintenance_cost_are_checked(self):
        result=self.run_case('domain')
        self.assertEqual(result['status'],'passed',result)
        self.assertEqual(result['observed']['candidate_cost'],1020)
        self.assertEqual(result['native_tool_pairs'],3)
        self.assertTrue(result['business_unchanged'])

    def test_oracle_change_cannot_sneak_into_prompt_or_make_false_pass(self):
        case=self.case('query'); case['expected']['sum']='ORACLE_ONLY_SENTINEL_123456789'
        with tempfile.TemporaryDirectory() as directory:
            result=self.api().run_case(case,mode='mock',output_dir=Path(directory))
            self.assertEqual(result['status'],'failed')
            self.assertEqual(result['observed']['sum'],4)
            transcript=(Path(directory)/'native-audit.json').read_text()
            self.assertNotIn('ORACLE_ONLY_SENTINEL_123456789',transcript)

    def test_missing_data_and_failed_tool_have_explicit_outcomes(self):
        for scenario in ('missing','bad_filter'):
            with self.subTest(scenario=scenario):
                result=self.run_case(scenario); self.assertEqual(result['status'],'passed',result)
                self.assertTrue(result['business_unchanged'])

    def test_confirmation_denial_untrusted_text_crash_and_repeat(self):
        result=self.run_case('approval'); self.assertEqual(result['status'],'passed',result)
        self.assertTrue(result['observed']['denial_unchanged'])
        self.assertTrue(result['observed']['text_cannot_approve'])
        self.assertTrue(result['observed']['recovered_same_receipt'])
        self.assertEqual(result['observed']['operation_count'],1)

    def test_real_artifacts_preserved_and_receipts_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            result=self.api().run_case(self.case('artifacts'),mode='mock',output_dir=Path(directory))
            self.assertEqual(result['status'],'passed',result)
            self.assertEqual(result['observed']['chart_values'],[4.0])
            self.assertTrue(any(Path(item['path']).suffix=='.png' for item in result['artifacts']))
            self.assertTrue(all(Path(item['path']).is_file() for item in result['artifacts']))

    def test_external_boundaries_do_not_claim_pass_or_contact_paid_api(self):
        for scenario in ('knowledge','no_evidence','map','qt'):
            with self.subTest(scenario=scenario):
                result=self.run_case(scenario)
                self.assertEqual(result['status'],'blocked_external'); self.assertTrue(result['failure_reason'])
        with patch.object(socket.socket,'connect',side_effect=AssertionError('Paid API forbidden')):
            result=self.api().run_case(self.case('query'),mode='live')
        self.assertEqual(result['status'],'blocked_unauthorized'); self.assertEqual(result['live_http_calls'],0)

    def test_unknown_scenario_or_mode_cannot_pass(self):
        for case,mode in [({**self.case('query'),'scenario':'unknown'},'mock'),(self.case('query'),'invalid')]:
            with self.subTest(mode=mode),self.assertRaises(ValueError): self.api().run_case(case,mode=mode)

    def test_cli_runs_all_cases_and_records_external_blocks(self):
        self.api()
        with tempfile.TemporaryDirectory() as directory:
            result=subprocess.run([sys.executable,'tools/evaluate_mas.py','--mode','mock','--output',directory],
                cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            summary=json.loads(result.stdout)
            self.assertFalse(summary['full_project_passed'])
            self.assertEqual(summary['failed'],0)
            self.assertGreater(summary['blocked'],0)
            self.assertEqual(summary['live_http_calls'],0)
            records=json.loads((Path(directory)/'results.json').read_text())['results']
            self.assertEqual(len(records),15)
            self.assertEqual(len({r['attempt_id'] for r in records}),15)

    def test_data_hash_binds_transformed_actual_inputs_not_just_original_fixture(self):
        import hashlib
        expected=json.loads((ROOT/'tests/fixtures/mas/physical-survey.json').read_text())
        expected['entities']['observations']=[]
        for inspection in expected['entities']['inspections']: inspection.pop('survey_metadata_json',None)
        digest=hashlib.sha256(json.dumps(expected,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        result=self.run_case('missing')
        self.assertEqual(result['data_hash'],digest)
        self.assertNotEqual(result['data_hash'],self.run_case('query')['data_hash'])

    def test_missing_or_incomplete_real_model_directory_cannot_pass_c3(self):
        for scenario in ('knowledge','no_evidence'):
            with self.subTest(scenario=scenario),tempfile.TemporaryDirectory() as directory:
                result=self.api().run_case(self.case(scenario),mode='mock',
                    output_dir=Path(directory)/'result',model_root=Path(directory)/'missing-models')
                self.assertEqual(result['status'],'blocked_external',result)
                self.assertIn('model',result['failure_reason'].lower())

    def test_retrieval_runtime_gate_rejects_lexical_or_failed_models(self):
        module=self.api()
        self.assertTrue(hasattr(module,'_require_real_retrieval'),'Actual hybrid inference gate is missing')
        ingest={'dense_indexed':True,'degradation':None}
        diagnostics={'embedding_signature':'embedding-hash','reranker_signature':'reranker-hash',
            'retrieval_mode':'hybrid_reranked','degradation':[],'backend_errors':{},'dense':[{'id':'x'}],'rerank':[{'id':'x'}]}
        module._require_real_retrieval(ingest,diagnostics)
        cases=[({'dense_indexed':False},{}),({'degradation':'inference failed'},{}),
            ({},{'embedding_signature':None}),({},{'reranker_signature':None}),
            ({},{'retrieval_mode':'bm25_only'}),({},{'retrieval_mode':'hybrid_no_reranker'}),
            ({},{'degradation':['runtime error']}),({},{'backend_errors':{'reranker':'failed'}}),
            ({},{'dense':[]}),({},{'rerank':[]})]
        for index,(a,b) in enumerate(cases):
            with self.subTest(index=index),self.assertRaises(ValueError):
                module._require_real_retrieval({**ingest,**a},{**diagnostics,**b})

    def test_wrong_pci_value_cannot_pass_domain_acceptance(self):
        from dataclasses import replace
        from services.mas import business_tools
        original=business_tools.assess_condition
        def incorrect(*args,**kwargs):
            result=original(*args,**kwargs); metrics=deepcopy(result.metrics)
            metrics['PCI'].update(value=0.0,raw_value=0.0,display_value='0.00',grade='差')
            return replace(result,metrics=metrics)
        with patch.object(business_tools,'assess_condition',incorrect): result=self.run_case('domain')
        self.assertEqual(result['status'],'failed',result)
        self.assertIn('pci',result['failure_reason'].lower())
