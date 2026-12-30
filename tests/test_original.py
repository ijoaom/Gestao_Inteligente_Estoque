"""Regressão da base sintética distribuída com o projeto."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from estoque_web.model import ingest, report, criteria_from


class DemoBaseTests(unittest.TestCase):
    def test_demo_workbook_imports_without_external_data(self):
        source = Path(__file__).resolve().parents[1] / 'data' / 'base_demonstracao_estoque.xlsx'
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / 'demo.sqlite'
            meta = ingest(source, db)
            self.assertEqual(meta['rows'], 480)
            self.assertEqual(meta['excluded'], 0)
            with sqlite3.connect(db) as conn:
                totals = report(conn, {}, criteria_from({}))['totals']
                self.assertGreater(totals['cost_excess'], 0)
                self.assertGreater(totals['official'], 0)


if __name__ == '__main__':
    unittest.main()
