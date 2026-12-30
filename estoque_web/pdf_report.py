"""Relatório PDF vetorial, independente de navegador instalado no servidor."""
from __future__ import annotations
import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
import reportlab
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from .model import DIMENSIONS
from .insights import executive_summary

FONT_PATH=Path(reportlab.__file__).parent/'fonts'
for name,filename in [('Dash','Vera.ttf'),('DashBold','VeraBd.ttf')]:
    if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(FONT_PATH/filename)))
NAVY='#253867'; BLUE='#3D639A'; ORANGE='#F47A22'; MUTED='#62718A'; LINE='#E1E7F0'; PALE='#F3F6FA'
PALETTE=[ORANGE,BLUE,'#87A5C8','#BDCDE0','#D6DFEB']
W,H=841.89,595.28


def br(v,n=0):return f'{v or 0:,.{n}f}'.replace(',','§').replace('.',',').replace('§','.')
def cash(v):return 'R$ '+br(v,2)
def compact(v):return 'R$ '+(br(v/1e6,2)+' mi' if v>=1e6 else br(v/1000,1)+' mil' if v>=1000 else br(v))
def fit(s,width,size=9):
    s=str(s)
    if pdfmetrics.stringWidth(s,'Dash',size)<=width:return s
    while s and pdfmetrics.stringWidth(s+'...','Dash',size)>width:s=s[:-1]
    return s+'...'


class Report:
    def __init__(self,data,options,logo):
        self.data=data;self.options=options;self.logo=logo;self.stream=io.BytesIO()
        self.c=canvas.Canvas(self.stream,pagesize=(W,H),pageCompression=1)
        self.c.setTitle(options.get('title') or 'Relatório de análise de estoque')
        self.c.setAuthor('Gestão Inteligente de Estoque');self.page=0
    def text(self,x,y,text,size=9,color=NAVY,bold=False):
        self.c.setFillColor(colors.HexColor(color));self.c.setFont('DashBold' if bold else 'Dash',size)
        self.c.drawString(x,y,str(text))
    def para(self,text,x,y,width,size=8.5,color=MUTED):
        p=Paragraph(escape(str(text)),ParagraphStyle('p',fontName='Dash',fontSize=size,leading=size*1.45,textColor=colors.HexColor(color)))
        _,height=p.wrap(width,10000);p.drawOn(self.c,x,y-height);return y-height
    def header(self,subtitle='Visão executiva'):
        if self.page:self.c.showPage()
        self.page+=1
        self.text(34,H-30,'GESTÃO INTELIGENTE DE ESTOQUE',8,MUTED,True)
        self.text(34,H-58,fit(self.options.get('title') or 'Acompanhamento de excesso',650,20),20,NAVY,True)
        date=datetime.fromisoformat(self.data['meta']['imported_at']).strftime('%d/%m/%Y %H:%M')
        self.text(34,H-77,f'{subtitle}  |  Atualizado em {date}',8,MUTED)
        self.c.drawImage(str(self.logo),W-137,H-73,width=103,height=42,mask='auto')
        self.c.setFillColor(colors.HexColor(ORANGE));self.c.rect(34,H-91,W-68,2,fill=1,stroke=0)
        f=self.data['filters']; labels={**DIMENSIONS,'sku':'SKU','giro':'Giro'}
        scope=' | '.join(('Exceto ' if k.endswith('__not') else '')+labels.get(k[:-5] if k.endswith('__not') else k,k)+': '+(', '.join(v) if v else 'Nenhuma opção') for k,v in f.items()) or 'Todas as lojas e carteiras'
        if self.data['search']:scope+=' | Busca: '+self.data['search']
        self.text(34,H-109,fit(scope,W-68,7.5),7.5,MUTED)
        self.c.setStrokeColor(colors.HexColor(LINE));self.c.line(34,38,W-34,38)
        self.text(34,24,'Excesso > 42 dias. Custo é capital imobilizado; venda é potencial. Não representa perda realizada.',6.7,MUTED)
        self.text(W-82,24,f'Página {self.page}',7,MUTED)
        self.c.bookmarkPage(f'pagina{self.page}')
    def cards(self):
        t=self.data['totals']; width=(W-86)/4
        cards=[('CAPITAL NO EXCESSO',compact(t['cost_excess'])),('VENDA POTENCIAL',compact(t['sale_potential'])),
               ('POSIÇÕES SKU-LOJA',br(t['official'])),('EXCESSO / SALDO POSITIVO',br(100*t['ratio'],1)+'%')]
        for i,(label,value) in enumerate(cards):
            x=34+i*(width+6);y=H-180
            self.c.setFillColor(colors.HexColor(PALE));self.c.roundRect(x,y,width,54,6,fill=1,stroke=0)
            self.text(x+12,y+37,label,7,MUTED,True);self.text(x+12,y+14,value,18,NAVY,True)
    def bars(self,rows,x,y,width,height,metric='cost_excess',label='name',title='',count=10):
        self.text(x,y,title,11,NAVY,True);y-=22
        rows=rows[:count];maxv=max([r.get(metric,0) for r in rows] or [0])
        if not rows or maxv<=0:self.text(x,y-25,'Sem exposição calculada neste recorte.',9,MUTED);return
        step=min(34,(height-25)/max(len(rows),1)); barw=width-118
        for i,r in enumerate(rows):
            name=r.get(label,'');name=(str(r['sku'])+' · '+name) if label=='product' else name
            self.text(x,y,fit(name,width-116,8),8,NAVY)
            self.text(x+width-112,y,compact(r.get(metric,0)),8,NAVY,True)
            yy=y-10;self.c.setFillColor(colors.HexColor(PALE));self.c.roundRect(x,yy,barw,5,2,fill=1,stroke=0)
            self.c.setFillColor(colors.HexColor(ORANGE if i==0 else BLUE));self.c.roundRect(x,yy,max(.3,barw*r.get(metric,0)/maxv),5,2,fill=1,stroke=0)
            y-=step
    def donut(self,rows,x,y):
        rows=[r for r in rows if r['cost_excess']>0];total=sum(r['cost_excess'] for r in rows)
        self.text(x-80,y+86,'Perfil de giro do excesso',11,NAVY,True)
        if not total:self.text(x-75,y,'Sem custo excedente.',9,MUTED);return
        angle=90
        for i,r in enumerate(rows):
            extent=360*r['cost_excess']/total
            self.c.setFillColor(colors.HexColor(PALETTE[i%len(PALETTE)]))
            self.c.wedge(x-63,y-63,x+63,y+63,angle,-extent,fill=1,stroke=0);angle-=extent
        self.c.setFillColor(colors.white);self.c.circle(x,y,43,fill=1,stroke=0)
        amount=compact(total);self.text(x-pdfmetrics.stringWidth(amount,'DashBold',11)/2,y+2,amount,11,NAVY,True)
        self.text(x-22,y-13,'no excesso',7,MUTED)
        yy=y-85
        for i,r in enumerate(rows):
            self.c.setFillColor(colors.HexColor(PALETTE[i%len(PALETTE)]));self.c.circle(x-100,yy+2,3,fill=1,stroke=0)
            self.text(x-90,yy,r['name'],7.5);self.text(x+35,yy,br(100*r['cost_excess']/total,1)+'%',7.5,MUTED);yy-=15
    def summary(self,y=180):
        lines=executive_summary(self.data,self.options.get('count',5)) if self.options.get('summary',True) else []
        note=self.options.get('note','').strip()
        if note:lines.append('Observação: '+note)
        if not lines:return
        self.text(34,y,'Principais pontos para a análise',10,NAVY,True);y-=14
        for line in lines:
            p=Paragraph(escape('• '+line),ParagraphStyle('s',fontName='Dash',fontSize=7.6,leading=10.6,textColor=colors.HexColor(MUTED)))
            _,height=p.wrap(W-68,10000)
            if y-height<51:
                self.header('Resumo da análise - continuação');y=H-135
            p.drawOn(self.c,34,y-height);y-=height+6
    def finish(self):self.c.save();return self.stream.getvalue()


def paragraph_list(r,lines,x,y,width,size=9):
    for line in lines:
        p=Paragraph(escape(line),ParagraphStyle('narrative',fontName='Dash',fontSize=size,leading=size*1.55,textColor=colors.HexColor(NAVY),spaceAfter=10))
        _,h=p.wrap(width,10000)
        if y-h<55:
            r.header('Panorama - continuação');y=H-140
        p.drawOn(r.c,x,y-h);y-=h+12
    return y


def table_rows(r,headers,rows,x,y,widths,row_height=29):
    total=sum(widths);r.c.setFillColor(colors.HexColor(PALE));r.c.roundRect(x,y-25,total,25,4,fill=1,stroke=0)
    xx=x
    for label,w in zip(headers,widths):r.text(xx+7,y-16,label,7,MUTED,True);xx+=w
    y-=25
    if not rows:
        r.text(x+8,y-27,'Nenhum registro neste recorte.',9,MUTED);return y-44
    for index,row in enumerate(rows):
        if y-row_height<52:
            r.header('Detalhamento - continuação');y=H-140
        if index%2==1:r.c.setFillColor(colors.HexColor('#FAFBFD'));r.c.rect(x,y-row_height,total,row_height,fill=1,stroke=0)
        xx=x
        for j,(value,w) in enumerate(zip(row,widths)):
            text=str(value if value is not None else '—')
            if j==1 and row_height>=29:
                p=Paragraph(escape(text),ParagraphStyle('cell',fontName='Dash',fontSize=7.4,leading=9,textColor=colors.HexColor(NAVY)))
                _,h=p.wrap(w-14,500)
                if h<=row_height-5:p.drawOn(r.c,xx+7,y-5-h)
                else:r.text(xx+7,y-17,fit(text,w-14,7.2),7.2)
            else:r.text(xx+7,y-17,fit(text,w-14,7.4),7.4,NAVY,text.startswith('R$ '))
            xx+=w
        r.c.setStrokeColor(colors.HexColor(LINE));r.c.line(x,y-row_height,x+total,y-row_height);y-=row_height
    return y


def draw_map(r,data,x,y,width,height):
    c=r.c;c.saveState();c.translate(x,y);c.scale(width/960,height/490)
    clip=c.beginPath();clip.rect(0,0,530,480);c.clipPath(clip,stroke=0)
    c.setFillColor(colors.HexColor('#EEF5FA'));c.rect(0,0,530,480,fill=1,stroke=0)
    c.setFillColor(colors.HexColor('#E1E9F3'));c.setStrokeColor(colors.HexColor('#B7C6D8'))
    for svg in data['paths']:
        # Paths já projetados em coordenadas locais pelo módulo geography.
        tokens=svg.replace('M','').replace(' Z','').split(' L');p=c.beginPath()
        for i,token in enumerate(tokens):
            xx,yy=map(float,token.split(','));(p.moveTo if i==0 else p.lineTo)(xx,490-yy)
        p.close();c.drawPath(p,stroke=1,fill=1)
    for label in data.get('city_labels', []):
        lx,ly=label['x'],490-label['y']
        c.setFont('DashBold',8)
        label_width=pdfmetrics.stringWidth(label['city'],'DashBold',8)
        if label['anchor']=='middle': left=lx-label_width/2
        elif label['anchor']=='end': left=lx-label_width
        else: left=lx
        c.setFillColor(colors.HexColor('#F8FBFE'))
        c.roundRect(left-3,ly-3,label_width+6,12,3,fill=1,stroke=0)
        c.setFillColor(colors.HexColor('#344D70'))
        c.drawString(left,ly,label['city'])
    for point in data['points']:
        px,py=point['x'],490-point['y'];c.setStrokeColor(colors.HexColor('#899FBF'));c.line(point['anchor_x'],490-point['anchor_y'],px,py);c.setFillColor(colors.HexColor(ORANGE if point['rank']==1 else BLUE));c.circle(px,py,point['radius'],fill=1,stroke=0)
        c.setFillColor(colors.white);c.setFont('DashBold',8);c.drawCentredString(px,py-3,point['code'])
    c.restoreState()
    xx=x+width*.57;yy=y+height-18
    row_step=max(27,(height-22)/max(1,len(data['points'])))
    for point in data['points']:
        r.text(xx,yy,point['name'],7.2,NAVY,True);r.text(xx,yy-12,cash(point['cost_excess'])+'  ·  '+br(point['ratio']*100,1)+'% do saldo',6.5,MUTED);yy-=row_step


def build_pdf(data,tops,detail,options,logo):
    """PDF com panorama, lojas, produtos e giro/entradas."""
    r=Report(data,options,logo);a=data['analysis'];t=data['totals'];count=options.get('count',5)
    entity=options.get('entity');scope=('Carteira' if options.get('mode')=='buyer' else 'Gerência')+': '+entity if entity else 'Recorte consolidado'
    r.header('01 / PANORAMA · '+scope);r.cards()
    if options.get('summary',True):
        r.text(34,H-205,'Leitura desta atualização',12,NAVY,True)
        paragraph_list(r,data['summary'],34,H-224,510,8.6)
        r.donut(data['giro'],W-143,H-285)
    else:
        r.bars(sorted(data['groups'],key=lambda g:-g['cost_excess']),34,H-205,480,300,
               title='Principais '+DIMENSIONS[data['group']].lower(),count=count)
        r.donut(data['giro'],W-143,H-285)
    if options.get('note','').strip():
        r.header('Observação da equipe');paragraph_list(r,[options['note']],34,H-145,W-68,11)

    r.header('02 / UNIDADES · Exposição no Triângulo Mineiro')
    stores=[s for s in a['store'] if s['official']>0]
    if stores:
        highest=max(stores,key=lambda s:s['cost_excess'])
        r.para(highest['name']+' reúne '+cash(highest['cost_excess'])+' de excesso a custo e '+cash(highest['sale_potential'])+' de venda potencial. A visualização destaca a exposição financeira por unidade; o percentual compara o excesso com o saldo positivo da própria unidade.',34,H-134,W-68,9)
    draw_map(r,a['map'],34,93,W-68,316)
    r.para(a['map']['note'],34,76,W-68,7)

    r.header('03 / TOP PRODUTOS · SKUs consolidados entre lojas')
    top_value=sum(p['cost_excess'] for p in a['products'][:count]);share=top_value/t['cost_excess'] if t['cost_excess'] else 0
    r.para(f'Os {min(count,len(a["products"]))} produtos abaixo representam '+br(share*100,1)+'% do custo excedente. A coluna de venda mostra a valorização potencial, não faturamento realizado.',34,H-133,W-68,9)
    rows=[[p['sku'],p['product'],br(p['stores']),cash(p['cost_excess']),cash(p['sale_potential']),br(p['excess_qty'],2),br(p['weight_excess'],2)] for p in a['products'][:count]]
    table_rows(r,['SKU','Produto','Lojas','Excesso a custo','Venda potencial','Qtd. excedente','Peso excedente'],rows,34,H-174,[60,223,37,112,112,110,120],row_height=31)
    r.para('Quantidade: unidade da fonte por SKU. Peso: escala reportada na planilha, sem conversão para kg. A venda potencial usa o preço da base.',34,74,W-68,7.5)

    r.header('04 / GIRO E ENTRADAS · Sem giro >= '+str(data['criteria']['no_turn'])+'d | Baixo giro >= '+str(data['criteria']['low'])+'d | Entrada ate '+str(data['criteria']['entry'])+'d')
    r.para(f'Neste recorte há {br(t["no_turn"])} posições sem giro e {br(t["low"])} com baixo giro. Entre os itens de giro fraco, {br(t["recent_weak"])} receberam entrada recente: '+cash(t['recent_cost'])+' de custo excedente. Entrada pode incluir transferência.',34,H-134,W-68,9)
    r.text(34,H-178,'Baixo giro e sem giro · maiores exposições por loja',10,NAVY,True)
    slow=sorted(a['alerts']['no_turn']+a['alerts']['low'],key=lambda p:-p['cost_excess'])[:5]
    rows=[[p['sku'],p['product'],p['store'],br(p['no_sale_days']),br(p['dde'],1),cash(p['cost_excess'])] for p in slow]
    bottom=table_rows(r,['SKU','Produto','Loja','Dias sem venda','DDE','Excesso a custo'],rows,34,H-192,[60,238,185,105,65,121],26)
    r.text(34,bottom-28,'Entradas recentes em itens de giro fraco',10,NAVY,True)
    rows=[[p['sku'],p['product'],p['store'],br(p['no_sale_days']),br(p['entry_days']),cash(p['cost_excess'])] for p in a['alerts']['recent_weak'][:5]]
    table_rows(r,['SKU','Produto','Loja','Dias sem venda','Dias entrada','Excesso a custo'],rows,34,bottom-36,[60,238,185,105,65,121],26)

    return r.finish()
