import io,sqlite3,tempfile,unittest
from pathlib import Path
from estoque_web import create_app,pdf_filename
from estoque_web.model import ingest,report,criteria_from,filters_from
from estoque_web.insights import rich_analysis,executive_summary
from estoque_web.seasonality import classify,migrate
from test_app import workbook,position
try:
 from pypdf import PdfReader
except ImportError:PdfReader=None

class V3Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.db=self.root/'base.sqlite';self.source=self.root/'base.xlsx'
  workbook(self.source,[position(sku=1,product='PANET VISCONTI FRUTAS',buyer='Carteira A',manager='Gerência A'),position(sku=2,product='Produto exclusivo B',buyer='Carteira B',manager='Gerência B',company=40)])
  self.meta=ingest(self.source,self.db)
 def tearDown(self):self.tmp.cleanup()
 def test_all_except_none_and_inclusion_intersection(self):
  with sqlite3.connect(self.db) as c:
   self.assertEqual(report(c,{},criteria_from({}))['totals']['rows'],2)
   self.assertEqual(report(c,filters_from({'buyer__not':['Carteira A']}),criteria_from({}))['totals']['rows'],1)
   self.assertEqual(report(c,filters_from({'buyer':[]}),criteria_from({}))['totals']['rows'],0)
   r=report(c,filters_from({'buyer':['Carteira A','Carteira B'],'buyer__not':['Carteira A']}),criteria_from({}))
   self.assertEqual(r['totals']['rows'],1);self.assertEqual(r['items'][0]['buyer'],'Carteira B')
 def test_season_rules_are_explicit(self):
  cases=[('PANET CASA SUICA','Natal'),('PERU TEMP SADIA CONG','Natal'),('OVO CHOC LACTA','Páscoa'),('COLOMBA PASCOAL','Páscoa'),('BANDEIRA FESTA JUNINA','Festas juninas'),('BACALHAU SAITH','Não identificado como sazonal'),('UVA PASSA','Não identificado como sazonal'),('PEITO DE PERU FATIADO','Não identificado como sazonal'),('CHOCOTUB HERSHEYS','Não identificado como sazonal')]
  for name,label in cases:self.assertEqual(classify({'product':name})[0],label,name)
 def test_manual_season_survives_rule_migration(self):
  with sqlite3.connect(self.db) as c:
   migrate(c,{'1':'Páscoa'});migrate(c,{'1':'Páscoa'})
   self.assertEqual(c.execute("SELECT DISTINCT season FROM items WHERE sku='1'").fetchone()[0],'Páscoa')
 def test_summary_focus_independent_of_chart_without_imperatives(self):
  with sqlite3.connect(self.db) as c:
   r=report(c,{},criteria_from({}),group='brand');r['analysis']=rich_analysis(c,{},criteria_from({}))
   buyer=' '.join(executive_summary(r,focus='buyer'));manager=' '.join(executive_summary(r,focus='manager'))
   self.assertTrue(buyer.startswith('Nesta atualização, temos'));self.assertIn('A carteira',buyer);self.assertIn('A gerência',manager)
   self.assertIn('venda potencial',manager);self.assertIn('PANET VISCONTI',manager)
   for phrase in ['Priorize','Investigue','Revise','Valide']:self.assertNotIn(phrase,buyer+manager)
 def test_filename_safe_and_custom(self):
  self.assertEqual(pdf_filename('Minha Carteira Dezembro.pdf'),'Minha Carteira Dezembro.pdf');self.assertNotIn('/',pdf_filename('../../Teste\r\nX.pdf'));self.assertEqual(pdf_filename('CON'),'Relatorio_CON.pdf')
 def test_map_value_comes_from_same_scope(self):
  with sqlite3.connect(self.db) as c:
   a=rich_analysis(c,{'buyer':['Carteira A']},criteria_from({}));self.assertEqual(len(a['map']['points']),1);self.assertAlmostEqual(a['map']['points'][0]['cost_excess'],580)
 @unittest.skipUnless(PdfReader,'pypdf opcional')
 def test_pdf_four_sections_and_single_wallet_scope(self):
  app=create_app(self.root/'data');app.extensions['stock_state'].update(id='test',db=self.db,meta=self.meta)
  cli=app.test_client();h={'Host':'127.0.0.1','X-App-Token':app.extensions['app_token']}
  r=cli.post('/api/export/pdf',json={'pdf':{'mode':'buyer','entity':'Carteira B','filename':'Carteira B dezembro.pdf','summary':True,'count':5}},headers=h)
  self.assertEqual(r.status_code,200);self.assertIn('Carteira%20B%20dezembro.pdf',r.headers['Content-Disposition'])
  pdf=PdfReader(io.BytesIO(r.data));self.assertEqual(len(pdf.pages),4);text='\n'.join(p.extract_text() for p in pdf.pages)
  for section in ['PANORAMA','LOJAS','TOP PRODUTOS','GIRO E ENTRADAS']:self.assertIn(section,text)
  self.assertIn('Produto exclusivo B',text);self.assertNotIn('PANET VISCONTI',text);self.assertNotIn('Carteira A',text)
  self.assertIn('Raio X - Carteira Carteira B',text)
  self.assertNotIn('100,0% do excesso a custo',text)
  self.assertNotIn('05 / POSIÇÕES DE ESTOQUE',text)
  self.assertNotIn('06 / ENTRE LOJAS',text)
