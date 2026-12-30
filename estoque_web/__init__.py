"""Aplicação Flask local, sem conexão com serviços externos."""
from __future__ import annotations

import base64
import csv
import io
import json
import logging
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import re
import unicodedata
from urllib.parse import quote

from flask import Flask, jsonify, render_template, request, Response
from werkzeug.exceptions import HTTPException

from .model import (DEFAULT_CRITERIA, DIMENSIONS, OCCURRENCES, SUM_FIELDS,
                    criteria_from, filters_from, ingest, query_base, report, transfers)
from .insights import top_products, visual_data, detail_data, executive_summary, rich_analysis
from .seasonality import migrate as migrate_seasons, SEASONS

CSV_LABELS = {
    'name': 'Grupo', 'cost_excess': 'Custo do excesso', 'sale_potential': 'Venda potencial',
    'weight_excess': 'Peso do excesso (escala da fonte)', 'excess_qty': 'Quantidade em excesso (unidade da fonte)',
    'official': 'Posições SKU-loja em excesso', 'ratio': 'Excesso / custo do saldo positivo',
    'stock_cost': 'Custo do saldo positivo', 'pending_extra': 'Custo incremental pendente',
    'no_turn': 'Sem giro em excesso', 'low': 'Baixo giro em excesso',
    'recent_weak': 'Giro fraco com entrada recente', 'pending_weak': 'Giro fraco com pedido aberto',
    'recent_cost': 'Custo excesso com entrada recente e giro fraco',
    'weak_pending_cost': 'Custo excesso com pedido e giro fraco', 'no_avg': 'Saldo sem média',
    'no_avg_cost': 'Custo saldo sem média', 'weight_issue': 'Peso a validar',
    'bad_register': 'Cadastro a revisar', 'unmeasured': 'Excesso sem média positiva',
    'bad_value': 'Excesso sem custo ou venda positivos', 'negative_stock': 'Saldo negativo',
    'missing_numeric': 'Campos numéricos ausentes ou inválidos', 'sku': 'Código produto',
    'product': 'Produto', 'store': 'Loja', 'buyer': 'Carteira / comprador', 'manager': 'Gerência',
    'category': 'Categoria', 'subgroup': 'Subgrupo', 'supplier': 'Fornecedor', 'brand': 'Marca',
    'section': 'Seção', 'department': 'Departamento', 'item_type': 'Tipo de item', 'giro': 'Faixa de giro',
    'no_sale_days': 'Dias sem venda', 'entry_days': 'Dias desde última entrada', 'dde': 'Dias de estoque',
    'qty': 'Saldo (unidade da fonte)', 'pending': 'Pedido pendente (unidade da fonte)',
    'avg': 'Média venda / dia', 'cost': 'Custo total da fonte', 'sale': 'Venda total da fonte',
    'weight': 'Peso total da fonte', 'source_row': 'Linha na planilha',
    'season':'Sazonalidade sugerida','season_rule':'Critério de sazonalidade',
    'origin': 'Loja origem', 'destination': 'Loja destino', 'cost_transfer': 'Custo estimado a remanejar',
}
ITEM_FIELDS = ['source_row', 'season','season_rule', 'sku', 'product', 'store', 'buyer', 'manager', 'department', 'section',
               'category', 'subgroup', 'supplier', 'brand', 'item_type', 'giro', 'no_sale_days',
               'entry_days', 'dde', 'qty', 'avg', 'pending', 'excess_qty', 'cost_excess',
               'sale_potential', 'weight_excess', 'pending_extra', 'stock_cost', 'cost', 'sale', 'weight',
               'official', 'no_turn', 'low', 'recent_weak', 'pending_weak', 'no_avg', 'unmeasured',
               'weight_issue', 'bad_value', 'bad_register', 'missing_numeric']


def money(v):
    return 'R$ ' + f'{v or 0:,.2f}'.replace(',', '§').replace('.', ',').replace('§', '.')


def br_number(v, places=0):
    return f'{v or 0:,.{places}f}'.replace(',', '§').replace('.', ',').replace('§', '.')


def br_date(value):
    return datetime.fromisoformat(value).strftime('%d/%m/%Y %H:%M')


def pdf_filename(value):
    if not isinstance(value,str) or len(value)>240:raise ValueError('Nome de arquivo inválido.')
    value=re.sub(r'[\x00-\x1f\\/:*?"<>|]','_',value).strip(' .')
    value=re.sub(r'\s+',' ',value)
    if value.lower().endswith('.pdf'):value=value[:-4]
    value=value[:120].strip(' .') or 'Relatorio_Excesso_Estoque'
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])',value):value='Relatorio_'+value
    return value+'.pdf'


def csv_content(rows, fields):
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n')
    writer.writerow([CSV_LABELS.get(k, k) for k in fields])
    for row in rows:
        values = []
        for k in fields:
            value = row.get(k)
            if value is None:
                value = ''
            elif isinstance(value, (float, int)):
                value = format(value, '.12g').replace('.', ',')
            else:
                value = str(value)
                if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')):
                    value = "'" + value
            values.append(value)
        writer.writerow(values)
    return '\ufeff' + buffer.getvalue()


def create_app(data_dir=None):
    app = Flask(__name__)
    root = Path(data_dir or Path(__file__).resolve().parent.parent / 'data')
    root.mkdir(parents=True, exist_ok=True)
    app.config.update(MAX_CONTENT_LENGTH=60 * 1024 * 1024, JSON_AS_ASCII=False)
    app.json.ensure_ascii = False
    token = secrets.token_urlsafe(32)
    lock = threading.Lock()
    jobs, cache = {}, OrderedDict()
    pointer = root / 'current.json'
    active = {'id': None, 'db': None, 'meta': None}
    overrides_path=root/'season_overrides.json'
    try:season_overrides=json.loads(overrides_path.read_text(encoding='utf-8'))
    except (OSError,ValueError):season_overrides={}
    if pointer.exists():
        try:
            saved = json.loads(pointer.read_text(encoding='utf-8'))
            db = root / (saved['id'] + '.sqlite')
            with sqlite3.connect(db) as c:
                metadata = json.loads(c.execute('SELECT value FROM meta').fetchone()[0])
                migrate_seasons(c,season_overrides)
            active.update(id=saved['id'], db=db, meta=metadata)
        except Exception:
            app.logger.exception('Não foi possível recuperar a última importação.')

    @app.before_request
    def local_only():
        host = urlsplit('http://' + request.host).hostname
        if host not in {'localhost', '127.0.0.1', '::1'}:
            return jsonify(error='Use o endereço local 127.0.0.1.'), 403
        if request.method == 'POST' and request.headers.get('X-App-Token') != token:
            return jsonify(error='Reabra a página do acompanhamento e tente novamente.'), 403

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Cache-Control'] = 'no-store' if request.path.startswith('/api') else 'no-cache'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    def snapshot():
        with lock:
            if not active['db']:
                raise ValueError('Importe a planilha para gerar as análises.')
            return dict(active)

    def payload():
        p = request.get_json(silent=True)
        if not isinstance(p, dict):
            raise ValueError('Requisição inválida.')
        filters = filters_from(p.get('filters', {}))
        criteria = criteria_from(p.get('criteria'))
        search = p.get('search', '')
        if not isinstance(search, str) or len(search) > 300:
            raise ValueError('A pesquisa precisa ter até 300 caracteres.')
        page = p.get('page', 1)
        if type(page) is not int or not 1 <= page <= 1000000:
            raise ValueError('Página inválida.')
        return p, filters, criteria, search, page

    def make_report(p, filters, criteria, search, page):
        focus=p.get('summary_focus','buyer')
        if focus not in {'buyer','manager'}:raise ValueError('Escolha resumo por carteira ou gerência.')
        current = snapshot()
        key = (current['id'], json.dumps([filters, criteria, p.get('group', 'buyer'),
               p.get('sort', 'cost_excess'), page, search, p.get('occurrence', 'official'),focus], sort_keys=True))
        with lock:
            found = cache.get(key)
            if found is not None:
                cache.move_to_end(key)
                return found, current
        start = time.perf_counter()
        with sqlite3.connect(current['db']) as conn:
            result = report(conn, filters, criteria, p.get('group', 'buyer'),
                            p.get('sort', 'cost_excess'), page, search, p.get('occurrence', 'official'))
            result['visual'] = visual_data(conn, filters, criteria, search)
            result['analysis'] = rich_analysis(conn,filters,criteria,search)
        for row in result['items']:
            row.pop('search_text', None)
        result.update(meta=current['meta'], seconds=round(time.perf_counter() - start, 3), dataset=current['id'])
        result['summary_focus']=focus
        result['summary'] = executive_summary(result,focus=focus)
        with lock:
            cache[key] = result
            while len(cache) > 8:
                cache.popitem(last=False)
        return result, current

    @app.get('/')
    def index():
        return render_template('index.html', token=token, dimensions=DIMENSIONS,
                               criteria=DEFAULT_CRITERIA)

    @app.get('/api/state')
    def state():
        with lock:
            running = next((dict(v, id=k) for k, v in jobs.items() if v['status'] == 'running'), None)
            return jsonify(meta=active['meta'], dataset=active['id'], job=running)

    @app.post('/api/upload')
    def upload():
        with lock:
            if any(v['status'] == 'running' for v in jobs.values()):
                return jsonify(error='Já há uma importação em andamento. Aguarde a conclusão.'), 409
        file = request.files.get('file')
        if not file or not file.filename or Path(file.filename).suffix.lower() not in {'.xlsx', '.xlsm'}:
            raise ValueError('Selecione uma planilha .xlsx ou .xlsm. Arquivos .xls precisam ser salvos como .xlsx.')
        job_id = uuid4().hex
        source = root / (job_id + '.xlsx')
        db_path = root / (job_id + '.sqlite')
        file.save(source)
        filename = Path(file.filename.replace('\\', '/')).name
        sheet = request.form.get('sheet', '').strip() or None
        with lock:
            # Confere novamente após a transferência, para impedir importações concorrentes.
            if any(v['status'] == 'running' for v in jobs.values()):
                source.unlink(missing_ok=True)
                return jsonify(error='Já há uma importação em andamento.'), 409
            jobs[job_id] = {'status': 'running', 'rows': 0, 'stage': 'Preparando a importação…'}

        def worker():
            def update(**kwargs):
                with lock:
                    jobs[job_id].update(kwargs)
            try:
                meta = ingest(source, db_path, filename, sheet, update)
                with sqlite3.connect(db_path) as c:migrate_seasons(c,season_overrides)
                pending_pointer = root / (job_id + '.json.tmp')
                pending_pointer.write_text(json.dumps({'id': job_id}), encoding='utf-8')
                pending_pointer.replace(pointer)
                with lock:
                    active.update(id=job_id, db=db_path, meta=meta)
                    cache.clear()
                    jobs[job_id].update(status='done', stage='Importação concluída', meta=meta)
                # Mantém uma cópia anterior para recuperação, sem acumular todas as importações.
                old = sorted(root.glob('*.sqlite'), key=lambda p: p.stat().st_mtime, reverse=True)
                for path in old[2:]:
                    try:
                        path.unlink()
                    except OSError:
                        pass
            except Exception as error:
                app.logger.exception('Falha de importação')
                message = str(error) if isinstance(error, ValueError) else 'Não foi possível ler esta planilha. Salve uma cópia .xlsx no Excel e tente novamente. Detalhes no console.'
                update(status='error', error=message, stage='A importação não foi concluída')
                db_path.unlink(missing_ok=True)
            finally:
                source.unlink(missing_ok=True)
                with lock:
                    finished = [k for k, v in jobs.items() if v['status'] != 'running']
                    for k in finished[:-10]:
                        jobs.pop(k, None)
        threading.Thread(target=worker, daemon=True).start()
        return jsonify(job=job_id), 202

    @app.get('/api/jobs/<job_id>')
    def job(job_id):
        with lock:
            if job_id not in jobs:
                return jsonify(error='Importação não encontrada. Reabra a página.'), 404
            return jsonify(jobs[job_id])

    @app.post('/api/options')
    def options():
        p, filters, criteria, search, page = payload()
        field = p.get('field')
        if field not in DIMENSIONS:
            raise ValueError('Campo de filtro inválido.')
        filters.pop(field, None)
        filters.pop(field+'__not', None)
        base, params = query_base(filters, criteria)
        from .model import normalize
        with sqlite3.connect(snapshot()['db']) as c:
            values = [r[0] for r in c.execute(base + f'SELECT DISTINCT "{field}" FROM final ORDER BY "{field}" COLLATE NOCASE', params)]
        q = normalize(p.get('query', ''))
        filtered = [v for v in values if q in normalize(v)]
        return jsonify(values=filtered[:120], total=len(filtered), available=len(values))

    @app.post('/api/dashboard')
    def dashboard():
        p, filters, criteria, search, page = payload()
        result, _ = make_report(p, filters, criteria, search, page)
        return jsonify(result)

    @app.post('/api/transfers')
    def transfer_api():
        p, filters, criteria, search, page = payload()
        if search:
            raise ValueError('Limpe a pesquisa de produto para analisar remanejamentos no recorte completo.')
        current = snapshot()
        with sqlite3.connect(current['db']) as c:
            result = transfers(c, filters, criteria)
        result['items'] = result['items'][:200]
        result['display_limit'] = 200
        return jsonify(result)

    @app.post('/api/top-products')
    def tops_api():
        p, filters, criteria, search, page = payload()
        with sqlite3.connect(snapshot()['db']) as c:
            result = top_products(c, filters, criteria, p.get('dimension','buyer'),
                                  p.get('count',5), search, p.get('occurrence','official'))
        return jsonify(result)

    @app.post('/api/detail')
    def details_api():
        p, filters, criteria, search, page = payload()
        with sqlite3.connect(snapshot()['db']) as c:
            result = detail_data(c,filters,criteria,p.get('field'),p.get('value'),p.get('sku'),
                                 p.get('count',10),search,p.get('occurrence','official'))
        return jsonify(result)

    @app.post('/api/summary')
    def summary_api():
        p,filters,criteria,search,page=payload()
        count=p.get('count',5)
        if type(count) is not int or count not in {5,10}: raise ValueError('Resumo inválido.')
        result,_=make_report(p,filters,criteria,search,page)
        return jsonify(lines=executive_summary(result,count,p.get('summary_focus','buyer')))

    @app.post('/api/season')
    def season_override_api():
        p=request.get_json(silent=True) or {};sku=p.get('sku');season=p.get('season')
        if not isinstance(sku,str) or not sku.isdigit() or season not in SEASONS:raise ValueError('SKU ou sazonalidade inválidos.')
        current=snapshot()
        with sqlite3.connect(current['db']) as c:
            if not c.execute('SELECT 1 FROM items WHERE sku=? LIMIT 1',(sku,)).fetchone():raise ValueError('SKU não encontrado.')
            c.execute('UPDATE items SET season=?,season_rule=? WHERE sku=?',(season,'Ajuste manual por SKU',sku))
        with lock:
            season_overrides[sku]=season
            tmp=overrides_path.with_suffix('.tmp');tmp.write_text(json.dumps(season_overrides,ensure_ascii=False),encoding='utf-8');tmp.replace(overrides_path)
            cache.clear()
        return jsonify(season=season)

    @app.post('/api/export/<kind>')
    def export(kind):
        p, filters, criteria, search, page = payload()
        result, current = make_report(p, filters, criteria, search, page)
        if kind == 'pdf':
            from .pdf_report import build_pdf
            options=p.get('pdf',{})
            if not isinstance(options,dict): raise ValueError('Opções do PDF inválidas.')
            mode=options.get('mode','executive'); count=options.get('count',5)
            if mode not in {'executive','buyer','manager'} or type(count) is not int or count not in {5,10}:
                raise ValueError('Escolha relatório executivo ou Top por comprador/gerência e Top 5 ou Top 10.')
            if type(options.get('summary',True)) is not bool: raise ValueError('Resumo inválido.')
            title=options.get('title','Acompanhamento de excesso')
            note=options.get('note','')
            if not isinstance(title,str) or len(title)>100 or not isinstance(note,str) or len(note)>800:
                raise ValueError('Título ou observação excede o limite permitido.')
            entity=options.get('entity','')
            if not isinstance(entity,str) or len(entity)>2000:raise ValueError('Carteira ou gerência inválida.')
            if mode in {'buyer','manager'}:
                available=[r['name'] for r in result['analysis'][mode]]
                if not entity and len(available)==1:entity=available[0]
                if not entity or entity not in available:raise ValueError('Escolha uma carteira ou gerência presente no recorte.')
                filters={**filters,mode:[entity]}
            focus=mode if mode in {'buyer','manager'} else options.get('focus',p.get('summary_focus','buyer'))
            group='category' if mode=='buyer' else 'buyer' if mode=='manager' else focus
            p={**p,'group':group,'summary_focus':focus}
            result,current=make_report(p,filters,criteria,search,1)
            result=dict(result)
            with sqlite3.connect(current['db']) as c:
                result['analysis']=rich_analysis(c,filters,criteria,search,count)
            result['summary']=executive_summary(result,count,focus)
            default_title='Raio X do excesso de estoque'
            if mode in {'buyer','manager'} and entity:
                default_title='Raio X - '+('Carteira' if mode=='buyer' else 'Gerência')+' '+entity
            elif len(filters.get('buyer',[]))==1:
                default_title='Raio X - Carteira '+filters['buyer'][0]
            elif len(filters.get('manager',[]))==1:
                default_title='Raio X - Gerência '+filters['manager'][0]
            if not title.strip() or title in {'Acompanhamento de excesso','Raio X do excesso de estoque'}:
                title=default_title
            options={**options,'title':title,'mode':mode,'entity':entity,'focus':focus}
            output=build_pdf(result,None,None,options,Path(app.static_folder)/'logo.png')
            filename=pdf_filename(options.get('filename') or ('Relatorio_'+(entity or 'Estoque')))
            ascii_name=unicodedata.normalize('NFKD',filename).encode('ascii','ignore').decode()
            return Response(output,content_type='application/pdf',headers={
                'Content-Disposition':f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'})
        if kind == 'html':
            logo = base64.b64encode((Path(app.static_folder) / 'logo.png').read_bytes()).decode()
            html = render_template('report.html', data=result, dimensions=DIMENSIONS,
                logo=logo, money=money, num=br_number, date=br_date,
                now=datetime.now().astimezone().strftime('%d/%m/%Y %H:%M'))
            return Response(html, mimetype='text/html', headers={'Content-Disposition': 'attachment; filename=Resumo_Excesso_Estoque.html'})
        if kind == 'groups':
            rows, fields = result['groups'], ['name'] + SUM_FIELDS + ['ratio']
        elif kind == 'buyers':
            rows, fields = result['buyers'], ['name'] + SUM_FIELDS
        elif kind == 'items':
            base, params = query_base(filters, criteria, search)
            occurrence = p.get('occurrence', 'official')
            with sqlite3.connect(current['db']) as c:
                c.row_factory = sqlite3.Row
                rows = [dict(r) for r in c.execute(base + 'SELECT * FROM final WHERE ' +
                    OCCURRENCES[occurrence] + ' ORDER BY cost_excess DESC,sku,store', params)]
            fields = ITEM_FIELDS
        elif kind == 'transfers':
            if search:
                raise ValueError('Limpe a pesquisa de produto para exportar remanejamentos.')
            with sqlite3.connect(current['db']) as c:
                rows = transfers(c, filters, criteria)['items']
            rows = [dict(r, cost_transfer=r['cost']) for r in rows]
            fields = ['sku', 'product', 'buyer', 'origin', 'destination', 'qty', 'cost_transfer']
        else:
            raise ValueError('Exportação inválida.')
        return Response(csv_content(rows, fields), content_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename=Excesso_Estoque_{kind}.csv'})

    @app.errorhandler(Exception)
    def error_handler(error):
        if isinstance(error, ValueError):
            return jsonify(error=str(error)), 400
        if isinstance(error, HTTPException):
            message = 'Arquivo maior que 60 MB. Exporte somente a base para um XLSX menor.' if error.code == 413 else error.description
            return jsonify(error=message), error.code
        app.logger.exception('Erro na aplicação')
        return jsonify(error='Não foi possível concluir esta operação. Tente novamente; veja os detalhes no console do servidor.'), 500

    app.extensions['stock_state'] = active
    app.extensions['app_token'] = token
    return app
