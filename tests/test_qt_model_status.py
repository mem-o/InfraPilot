"""Local model status is a read-only check, never a preparation/inference claim."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class ModelStatusTests(unittest.TestCase):
    def status(self, root):
        self.assertIsNotNone(importlib.util.find_spec('ui_qt.model_status'),
                             'Read-only model file status is not implemented')
        from ui_qt.model_status import inspect_local_models
        return inspect_local_models(root)

    def test_unconfigured_is_explicit_and_does_not_prepare(self):
        with patch('tools.prepare_mas_models.prepare', side_effect=AssertionError('no preparation')):
            result = self.status(None)
        self.assertEqual(result['status'], 'not_configured')
        self.assertFalse(result['inference_verified'])
        self.assertEqual(len(result['models']), 2)
        self.assertTrue(all(row['status'] == 'not_configured' for row in result['models']))

    def test_missing_root_is_not_created(self):
        with tempfile.TemporaryDirectory() as root:
            missing = Path(root) / 'missing-models'
            result = self.status(missing)
            self.assertFalse(missing.exists())
        self.assertEqual(result['status'], 'unavailable')
        self.assertTrue(all(row['status'] == 'unavailable' for row in result['models']))
        self.assertTrue(all(row['reason'] for row in result['models']))

    def test_file_validation_is_reported_separately_from_runtime_inference(self):
        from tools.prepare_mas_models import PINNED_MODELS
        with tempfile.TemporaryDirectory() as root:
            before = list(Path(root).iterdir())
            with patch('tools.prepare_mas_models.verify_ready',
                       side_effect=lambda directory, spec: {'signature': spec['revision'], 'files': []}) as verify:
                result = self.status(root)
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(list(Path(root).iterdir()), before)
        self.assertEqual(result['status'], 'files_verified')
        self.assertFalse(result['inference_verified'])
        self.assertEqual([row['model_id'] for row in result['models']], [m['model_id'] for m in PINNED_MODELS])
        self.assertTrue(all(row['status'] == 'files_verified' for row in result['models']))
        self.assertIn('推理尚未验证', result['summary'])

    def test_one_failure_retains_verified_model_and_bm25_limitation(self):
        def check(directory, spec):
            if 'reranker' in spec['model_id']: raise ValueError('hash mismatch')
            return {'signature': 'verified-embedding', 'files': []}
        with patch('tools.prepare_mas_models.verify_ready', side_effect=check):
            result = self.status('/unused-explicit-model-root')
        self.assertEqual(result['status'], 'partial')
        self.assertEqual([m['status'] for m in result['models']], ['files_verified', 'unavailable'])
        self.assertIn('hash mismatch', result['models'][1]['reason'])
        self.assertIn('检索', result['summary'])
        self.assertFalse(result['inference_verified'])

    def test_invalid_ready_marker_and_extra_files_remain_byte_identical(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'bge-small-zh-v1.5'; path.mkdir()
            (path/'ready.json').write_text('{"invalid":true}')
            (path/'extra.txt').write_text('keep-me')
            before = {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob('*') if p.is_file()}
            result = self.status(root)
            after = {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(result['status'], 'unavailable')

if __name__ == '__main__': unittest.main()
