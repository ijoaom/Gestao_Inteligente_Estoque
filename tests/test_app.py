"""Testes de integridade, política, filtros, alocação e substituição de importações."""
import hashlib
import io
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from openpyxl import Workbook

from estoque_web import create_app, csv_content
from estoque_web.model import (HEADERS, DEFAULT_CRITERIA, calculate, criteria_from,
                               filters_from, ingest, number, report, transfers)


def position(sku=1, company=36, **changes):
    row = {k: 'Exemplo' for k in HEADERS}
    row.update(company_id=company, company_name=f'{company:03d} - Unidade {company:03d}', sku=sku, qty=100, cost=1000, sale=1500, pending=20,
               avg=1, dde=100, entry_days=4, no_sale_days=35, weight=200,
               manager='Gerente A', buyer='Carteira A', supplier='Fornecedor A', brand='Marca A')
    row.update(changes)
    return row


def workbook(path, rows, header_offset=0, rename=None):
    w = Workbook()
    s = w.active
    s.title = 'Base Dados'
    for _ in range(header_offset):
        s.append(['Título livre'])
    keys = list(HEADERS)
    s.append([rename(HEADERS[k]) if rename else HEADERS[k] for k in keys])
    for r in rows:
        s.append([r.get(k) for k in keys])
    w.save(path)


class CalculationTests(unittest.TestCase):
    def test_strict_42_policy_and_positive_stock(self):
        for dde, qty, flag in [(42, 100, 0), (42.001, 100, 1), (200, 0, 0), (200, -10, 0)]:
            r = calculate(position(dde=dde, qty=qty))
            self.assertEqual(r['official'], flag)
        r = calculate(position())
        self.assertEqual(r['excess_qty'], 58)
        self.assertEqual(r['cost_excess'], 580)
        self.assertAlmostEqual(r['sale_potential'], 870, places=8)
        self.assertAlmostEqual(r['weight_excess'], 116, places=8)

    def test_missing_average_is_not_zero_and_not_quantified(self):
        r = calculate(position(avg=None))
        self.assertEqual((r['official'], r['unmeasured'], r['no_avg']), (1, 1, 0))
        self.assertEqual(r['cost_excess'], 0)
        self.assertEqual(calculate(position(avg=0))['no_avg_cost'], 1000)

    def test_pending_on_positions_below_policy(self):
        r = calculate(position(qty=20, dde=20, pending=30))
        self.assertEqual(r['official'], 0)
        self.assertEqual(r['pending_extra'], 400)  # (30 - (42 - 20)) × 1000 / 20

    def test_numbers_and_criteria_validation(self):
        self.assertEqual(number('R$ 1.234,56'), 1234.56)
        self.assertEqual(number('1.234'), 1234)
        self.assertIsNone(number('#N/A'))
        self.assertIsNone(number(float('inf')))
        for c in [{'low':30,'no_turn':15}, {'entry':-1}, {'low':1.5}, {'low':True}, {'transfer_days':43}]:
            with self.assertRaises(ValueError):
                criteria_from(c)
        with self.assertRaises(ValueError):
            filters_from({'arbitrary SQL': ['x']})

    def test_csv_formula_protection(self):
        result = csv_content([{'name':'=SUM(A1:A2)','cost':-10}], ['name','cost'])
        self.assertIn("'=SUM(A1:A2)", result)
        self.assertIn(';-10', result)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root/'source.xlsx'
        self.db = self.root/'dataset.sqlite'

    def tearDown(self):
        self.temp.cleanup()

    def load(self, rows, **kwargs):
        workbook(self.path, rows, **kwargs)
        original_hash = hashlib.sha256(self.path.read_bytes()).hexdigest()
        meta = ingest(self.path, self.db)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), original_hash)
        return meta

    def test_full_read_totals_exclusion_and_new_rows(self):
        meta = self.load([position(), position(sku=2), position(sku=0, company=0)],header_offset=2,
                         rename=lambda s: s.replace('ç','c').replace('ã','a').upper())
        self.assertEqual((meta['rows'], meta['excluded']), (2,1))
        with sqlite3.connect(self.db) as c:
            self.assertEqual(report(c,{},criteria_from({}))['totals']['cost_excess'],1160)
        c.close()
        self.db.unlink()
        meta = self.load([position(sku=i) for i in range(1,204)])
        self.assertEqual(meta['rows'],203)

    def test_bad_declared_excel_dimensions_do_not_limit_rows(self):
        from zipfile import ZipFile, ZIP_DEFLATED
        workbook(self.path,[position(sku=i) for i in range(1,4)])
        with ZipFile(self.path) as z:
            entries={i.filename:z.read(i.filename) for i in z.infolist()}
        import re
        entries['xl/worksheets/sheet1.xml']=re.sub(rb'<dimension ref="[^"]+"',b'<dimension ref="A1:A1"',entries['xl/worksheets/sheet1.xml'])
        with ZipFile(self.path,'w',ZIP_DEFLATED) as z:
            for k,v in entries.items(): z.writestr(k,v)
        self.assertEqual(ingest(self.path,self.db)['rows'],3)

    def test_duplicate_positions_are_rejected(self):
        workbook(self.path,[position(),position()])
        with self.assertRaisesRegex(ValueError,'duplicidades'):
            ingest(self.path,self.db)

    def test_filters_days_and_pending_scope(self):
        self.load([position(),position(sku=2,no_sale_days=15,entry_days=15),
                   position(sku=3,no_sale_days=14),position(sku=4,no_sale_days=None),
                   position(sku=5,qty=20,dde=20,pending=30,buyer='Carteira B')])
        with sqlite3.connect(self.db) as c:
            r=report(c,{},criteria_from({}))
            self.assertEqual(r['totals']['no_turn'],1)
            self.assertEqual(r['totals']['low'],1)
            self.assertEqual(r['totals']['recent_weak'],1)
            self.assertEqual(r['totals']['pending_weak'],2)
            filtered=report(c,{'buyer':['Carteira B']},criteria_from({}))
            self.assertEqual(filtered['totals']['official'],0)
            self.assertEqual(filtered['totals']['pending_extra'],400)
            self.assertEqual(filtered['totals']['rows'],1)
            searched=report(c,{},criteria_from({}),search='exemplo')
            self.assertEqual(searched['totals']['rows'],5)

    def test_transfer_allocation_caps_and_filter_scope(self):
        self.load([position(company=36),position(company=28,qty=70),
                   position(company=40,qty=0,dde=0),position(company=42,qty=0,dde=0)])
        with sqlite3.connect(self.db) as c:
            r=transfers(c,{},criteria_from({}))
            self.assertEqual(sum(x['qty'] for x in r['items']),28)
            by_destination={}
            for x in r['items']:
                by_destination[x['destination']]=by_destination.get(x['destination'],0)+x['qty']
                self.assertNotEqual(x['origin'],x['destination'])
            self.assertTrue(all(q<=14 for q in by_destination.values()))
            self.assertEqual(transfers(c,{'store':['136 · Unidade 136']},criteria_from({}))['total'],0)

    def test_upload_routes_exports_persistence_and_failed_replacement(self):
        app=create_app(self.root/'appdata')
        app.testing=True
        client=app.test_client()
        h={'Host':'127.0.0.1','X-App-Token':app.extensions['app_token']}
        self.assertEqual(client.get('/',headers=h).status_code,200)
        self.assertEqual(client.post('/api/dashboard',json={},headers={'Host':'127.0.0.1'}).status_code,403)
        self.assertEqual(client.get('/api/state',headers={'Host':'evil.example'}).status_code,403)

        def upload_bytes(content):
            r=client.post('/api/upload',data={'file':(io.BytesIO(content),'base.xlsx')},headers=h)
            self.assertEqual(r.status_code,202)
            job=r.json['job']
            deadline=time.time()+10
            while time.time()<deadline:
                status=client.get('/api/jobs/'+job,headers=h).json
                if status['status']!='running': return status
                time.sleep(.02)
            self.fail('A importação de teste excedeu 10 segundos')

        workbook(self.path,[position()])
        self.assertEqual(upload_bytes(self.path.read_bytes())['status'],'done')
        first=client.get('/api/state',headers=h).json['dataset']
        self.assertEqual(client.post('/api/dashboard',json={},headers=h).json['totals']['official'],1)
        for route in ['groups','buyers','items','transfers','html']:
            r=client.post('/api/export/'+route,json={},headers=h)
            self.assertEqual(r.status_code,200,route)
            self.assertIn('attachment',r.headers['Content-Disposition'])
        options=client.post('/api/options',json={'field':'buyer'},headers=h)
        self.assertEqual(options.json['values'],['Carteira A'])
        self.assertEqual(upload_bytes(b'broken workbook')['status'],'error')
        self.assertEqual(client.get('/api/state',headers=h).json['dataset'],first)
        other=create_app(self.root/'appdata')
        self.assertEqual(other.test_client().get('/api/state',headers={'Host':'127.0.0.1'}).json['meta']['rows'],1)


if __name__=='__main__':
    unittest.main()
