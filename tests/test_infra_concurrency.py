"""Two callers must not bypass a single target snapshot or duplicate a receipt."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path

from services.infra.contracts import ImportBatch, QuerySpec
from services.infra.repository import InfraRepository


class InfraConcurrencyTests(unittest.TestCase):
    def test_concurrent_duplicate_operation_commits_once(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = InfraRepository(Path(directory) / 'test.db')
            repo.migrate()
            batch = ImportBatch({'id':'demo','kind':'simulated'}, {'assets':[
                {'id':'r','asset_type':'road','name':'Synthetic road'}]})
            expected = repo.snapshot_hash()
            def call(_):
                return repo.apply_import(batch, operation_id='same', expected_hash=expected)
            with ThreadPoolExecutor(max_workers=2) as pool:
                receipts = list(pool.map(call, range(2)))
            self.assertEqual(receipts[0], receipts[1])
            self.assertEqual(repo.query(QuerySpec('assets')).total_count, 1)
            self.assertEqual(repo.query(QuerySpec('operations')).total_count, 1)

    def test_competing_snapshot_writers_cannot_both_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = InfraRepository(Path(directory) / 'test.db')
            repo.migrate()
            expected = repo.snapshot_hash()
            def call(n):
                batch = ImportBatch({'id':'demo'+str(n),'kind':'simulated'}, {'assets':[
                    {'id':'r'+str(n),'asset_type':'road','name':'Synthetic road'}]})
                try:
                    return repo.apply_import(batch, operation_id=str(n), expected_hash=expected)
                except ValueError as error:
                    return str(error)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(call, range(2)))
            self.assertEqual(sum(isinstance(result, str) and 'Stale' in result for result in results), 1)
            self.assertEqual(repo.query(QuerySpec('assets')).total_count, 1)
            self.assertEqual(repo.query(QuerySpec('operations')).total_count, 1)


if __name__ == '__main__':
    unittest.main()
