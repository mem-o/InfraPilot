"""An owned preview may reopen but must never repair its stored schema."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main_qt import preview_context


class PreviewIntegrityTests(unittest.TestCase):
    def test_reopen_never_initializes_or_reseeds_legacy_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'preview'
            with preview_context(directory=path):
                pass
            with sqlite3.connect(path / 'preview.db') as connection:
                connection.execute('DELETE FROM settings')
            before = (path / 'preview.db').read_bytes()
            with patch('services.storage.LocalStorage.initialize', side_effect=AssertionError('no reopen initialize')):
                with preview_context(directory=path):
                    pass
            self.assertEqual((path / 'preview.db').read_bytes(), before)

    def test_incomplete_legacy_tables_and_columns_are_rejected_without_repair(self):
        for mutation in ('DROP TABLE ai_analyses',
                         'ALTER TABLE decisions DROP COLUMN dispatch_csv_path'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / 'preview'
                with preview_context(directory=path):
                    pass
                with sqlite3.connect(path / 'preview.db') as connection:
                    connection.execute(mutation)
                before = (path / 'preview.db').read_bytes()
                with self.assertRaises(ValueError):
                    with preview_context(directory=path):
                        self.fail('Incomplete preview was accepted')
                self.assertEqual((path / 'preview.db').read_bytes(), before)

    def test_incomplete_infrastructure_schema_is_rejected_without_repair(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'preview'
            with preview_context(directory=path):
                pass
            with sqlite3.connect(path / 'preview.db') as connection:
                connection.execute('DROP TABLE infra_operations')
            before = (path / 'preview.db').read_bytes()
            with self.assertRaises(ValueError):
                with preview_context(directory=path):
                    self.fail('Incomplete infrastructure preview was accepted')
            self.assertEqual((path / 'preview.db').read_bytes(), before)

    def test_non_object_marker_is_refused_cleanly_without_opening_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'preview'
            with preview_context(directory=path):
                pass
            (path / '.infrapilot-disposable-preview.json').write_text(json.dumps([]))
            before = (path / 'preview.db').read_bytes()
            with self.assertRaises(ValueError):
                with preview_context(directory=path):
                    self.fail('Malformed marker was accepted')
            self.assertEqual((path / 'preview.db').read_bytes(), before)
