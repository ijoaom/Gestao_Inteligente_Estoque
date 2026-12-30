import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
try:
    from pypdf import PdfReader
except ImportError:
    PdfReader=None
from estoque_web import create_app
from estoque_web.model import criteria_from,ingest,report
from estoque_web.insights import top_products,detail_data,visual_data
from test_app import workbook,position

class VisualReportsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'input.xlsx';self.db=self.root/'dataset.sqlite'
        rows=[position(sku=i,cost=i*100,buyer='Carteira A') for i in range(1,13)]
        rows+=[position(sku=12,company=40,cost=2000,buyer='Carteira A')]
        rows+=[position(sku=90,buyer='Carteira B',manager='Gerente B',no_sale_days=4)]
        workbook(self.source,rows);ingest(self.source,self.db)
    def tearDown(self):self.temp.cleanup()
    def test_top_is_sku_consolidated_and_counts_are_exact(self):
        with sqlite3.connect(self.db) as c:
            a=top_products(c,{},criteria_from({}),count=5)['groups'][0]
            b=top_products(c,{},criteria_from({}),count=10)['groups'][0]
            self.assertEqual((len(a['items']),len(b['items'])),(5,10))
            self.assertEqual(a['items'][0]['sku'],'12');self.assertEqual(a['items'][0]['stores'],2)
            self.assertAlmostEqual(a['items'][0]['cost_excess'],.58*(1200+2000))
            self.assertEqual(a['skus'],12);self.assertLessEqual(a['share'],1)
            self.assertEqual(len({r['sku'] for r in a['items']}),5)
    def test_detail_preserves_scope_and_sku_is_exact(self):
        with sqlite3.connect(self.db) as c:
            r=detail_data(c,{'buyer':['Carteira A']},criteria_from({}),sku='12')
            self.assertEqual(len(r['positions']),2);self.assertTrue(all(x['sku']=='12' for x in r['positions']))
            with self.assertRaises(ValueError):detail_data(c,{'buyer':['Carteira A']},criteria_from({}),'buyer','Carteira B')
    def test_giro_filter_and_heatmap_reconcile(self):
        with sqlite3.connect(self.db) as c:
            r=report(c,{'giro':['Sem giro']},criteria_from({}))
            self.assertEqual(r['totals']['rows'],13);self.assertEqual(r['totals']['no_turn'],13)
            allr=report(c,{},criteria_from({}));v=visual_data(c,{},criteria_from({}))
            self.assertAlmostEqual(sum(x['value'] for x in v['matrix']),allr['totals']['cost_excess'])
            self.assertGreater(v['actions']['weak_pending_extra'],0)
    @unittest.skipUnless(PdfReader,'Instale pypdf para verificar o conteúdo do PDF nos testes')
    def test_pdf_download_summary_toggle_and_per_group(self):
        import json
        app=create_app(self.root/'data')
        with sqlite3.connect(self.db) as c:meta=json.loads(c.execute('SELECT value FROM meta').fetchone()[0])
        app.extensions['stock_state'].update(id='test',db=self.db,meta=meta)
        cli=app.test_client();h={'Host':'127.0.0.1','X-App-Token':app.extensions['app_token']}
        for mode,summary,pages in [('executive',True,4),('executive',False,4),('buyer',False,4),('manager',False,4)]:
            r=cli.post('/api/export/pdf',json={'pdf':{'mode':mode,'count':5,'summary':summary,'entity':'Carteira A' if mode=='buyer' else 'Gerente A' if mode=='manager' else '','filename':'Meu relatório.pdf'}},headers=h)
            self.assertEqual(r.status_code,200);self.assertTrue(r.data.startswith(b'%PDF-'))
            pdf=PdfReader(io.BytesIO(r.data));self.assertEqual(len(pdf.pages),pages)
            content='\n'.join(p.extract_text() for p in pdf.pages)
            self.assertEqual('Nesta atualização, temos' in content,summary);self.assertIn('Atualizado em',content)
        self.assertEqual(cli.post('/api/export/pdf',json={'pdf':{'count':500}},headers=h).status_code,400)
    def test_alias_uses_display_store_not_internal_company_id(self):
        p=self.root/'alias.xlsx';db=self.root/'alias.sqlite'
        workbook(p,[position(company=228,company_name='028-UNIDADE A'),position(company=235,company_name='035-UNIDADE B')]);ingest(p,db)
        with sqlite3.connect(db) as c:labels=[x[0] for x in c.execute('SELECT store FROM items ORDER BY company_id')]
        self.assertEqual(labels,['028 · 028-UNIDADE A','035 · 035-UNIDADE B'])
