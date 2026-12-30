"""Leitura, padronização e cálculo auditável da base importada. Não altera o Excel."""
from __future__ import annotations

import json
import math
import re
import sqlite3
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from openpyxl import load_workbook
from .seasonality import classify

POLICY = 42
DIMENSIONS = {
    'buyer': 'Carteira / comprador', 'store': 'Loja', 'manager': 'Gerência',
    'subgroup': 'Subgrupo', 'category': 'Categoria', 'supplier': 'Fornecedor',
    'brand': 'Marca', 'supplier_brand': 'Fornecedor × marca', 'section': 'Seção',
    'department': 'Departamento', 'item_type': 'Tipo de item', 'season': 'Sazonalidade',
}
HEADERS = {
    'item_type': 'Revenda', 'manager': 'Gerente', 'buyer': 'Comprador',
    'department': 'Departamento', 'section': 'Seção', 'category': 'Categoria',
    'subgroup': 'Subgrupo', 'brand': 'Marca', 'supplier': 'Fornecedor',
    'company_id': 'Código Empresa', 'company_name': 'Empresa',
    'sku': 'Código Produto', 'product': 'Produto',
    'qty': 'Soma de Quantidade Disponível', 'sale': 'Soma de Valor Preço de Venda',
    'cost': 'Soma de Valor Custo Líquido', 'pending': 'Soma de Qtd. Pend. Ped.Compra',
    'avg': 'Soma de Média Vda/Dia', 'dde': 'Soma de Dias de Estoque',
    'entry_days': 'Soma de Dias Ult. Entrada',
    'no_sale_days': 'Soma de Quantidade  Dias Sem Vendas',
    'weight': 'Soma de Peso Líquido',
}
REQUIRED = {'company_id', 'sku', 'product', 'qty', 'sale', 'cost', 'avg'}
NUMERIC = ['qty', 'sale', 'cost', 'pending', 'avg', 'dde', 'entry_days', 'no_sale_days', 'weight']
# Sinônimos comuns de cabeçalhos. Novos layouts podem ser acomodados aqui
# ou por meio de uma configuração de mapeamento específica da empresa.
HEADER_ALIASES = {
    'item_type': ['Tipo', 'Tipo de item', 'Natureza'],
    'manager': ['Gerente', 'Responsável', 'Gestor'],
    'buyer': ['Comprador', 'Carteira', 'Responsável pela compra'],
    'company_id': ['Código Empresa', 'Código Loja', 'Cod Loja', 'Código Unidade', 'ID Loja', 'ID Unidade'],
    'company_name': ['Empresa', 'Loja', 'Nome Loja', 'Unidade', 'Nome Unidade'],
    'sku': ['Código Produto', 'Código do Produto', 'Cod Produto', 'SKU', 'ID Produto'],
    'product': ['Produto', 'Descrição Produto', 'Descrição do Produto', 'Nome Produto'],
    'qty': ['Quantidade Disponível', 'Saldo', 'Estoque Atual', 'Quantidade em Estoque'],
    'sale': ['Valor Preço de Venda', 'Valor de Venda', 'Venda Total', 'Valor Venda'],
    'cost': ['Valor Custo Líquido', 'Custo Total', 'Valor de Custo', 'Custo Estoque'],
    'pending': ['Qtd. Pend. Ped.Compra', 'Quantidade Pedido Pendente', 'Pedido Pendente'],
    'avg': ['Média Vda/Dia', 'Média Venda Dia', 'Venda Média Diária', 'Média Diária'],
    'dde': ['Dias de Estoque', 'DDE', 'Cobertura de Estoque'],
    'entry_days': ['Dias Ult. Entrada', 'Dias desde Última Entrada', 'Dias Última Entrada'],
    'no_sale_days': ['Quantidade Dias Sem Vendas', 'Dias Sem Venda', 'Dias sem Vendas'],
    'weight': ['Peso Líquido', 'Peso Total', 'Peso'],
}
COMPUTED = ['official', 'excess_qty', 'cost_excess', 'sale_potential', 'weight_excess',
            'stock_cost', 'pending_extra', 'no_avg', 'no_avg_cost', 'bad_register',
            'unmeasured', 'bad_value', 'negative_stock', 'missing_numeric']
TEXT_COLS = [k for k in HEADERS if k not in NUMERIC and k != 'company_id'] + ['store', 'supplier_brand', 'search_text', 'season', 'season_rule']
COLS = ['source_row', 'company_id'] + TEXT_COLS + NUMERIC + COMPUTED


def normalize(value):
    s = unicodedata.normalize('NFKD', str(value or ''))
    return ' '.join(''.join(c for c in s if not unicodedata.combining(c)).lower().split())


def header_key(value):
    return re.sub(r'[^a-z0-9]', '', normalize(value).removeprefix('soma de '))


def text_value(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(int(value)) if float(value).is_integer() else str(value)
    value = ' '.join(str(value or '').replace('\xa0', ' ').split())
    return 'Sem cadastro' if value.upper() in {'', '-', '0', '#N/A', '#N/D', '#VALUE!', '#REF!'} else value


def number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        s = value.strip().replace('\xa0', '').replace(' ', '').replace('R$', '')
        if ',' in s:
            s = s.replace('.', '').replace(',', '.')
        elif re.fullmatch(r'[+-]?\d{1,3}(?:\.\d{3})+', s):
            s = s.replace('.', '')
        try:
            value = float(s)
        except (ValueError, TypeError):
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def positive(v):
    return max(0.0, v or 0.0)


def calculate(row):
    qty, avg, dde = row['qty'] or 0, row['avg'], row['dde']
    official = qty > 0 and dde is not None and dde > POLICY
    cover = POLICY * avg if avg is not None and avg > 0 else None
    excess = max(0, qty - cover) if official and cover is not None else 0
    part = excess / qty if qty > 0 else 0
    pending = positive(row['pending'])
    row.update(
        official=int(official), excess_qty=excess,
        cost_excess=positive(row['cost']) * part,
        sale_potential=positive(row['sale']) * part,
        weight_excess=positive(row['weight']) * part,
        stock_cost=positive(row['cost']) if qty > 0 else 0,
        pending_extra=(max(0, pending - max(0, cover - qty)) * positive(row['cost']) / qty
                       if qty > 0 and pending > 0 and cover is not None else 0),
        no_avg=int(qty > 0 and avg == 0),
        no_avg_cost=positive(row['cost']) if qty > 0 and avg == 0 else 0,
        bad_register=int(official and any(row[k] == 'Sem cadastro' for k in
                         ['item_type', 'manager', 'buyer', 'supplier', 'brand', 'category', 'subgroup'])),
        unmeasured=int(official and cover is None),
        bad_value=int(official and (not row['cost'] or row['cost'] <= 0 or not row['sale'] or row['sale'] <= 0)),
        negative_stock=int(qty < 0),
        missing_numeric=int(any(row[k] is None for k in NUMERIC)),
    )
    return row


def ingest(path, db_path, filename=None, sheet_name=None, progress=lambda **kw: None):
    start = time.perf_counter()
    try:
        with ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 1_500_000_000:
                raise ValueError('Arquivo descompactado muito grande. Use somente a base de dados em um XLSX.')
    except BadZipFile as e:
        raise ValueError('O arquivo não é um XLSX válido. Salve a base como .xlsx e tente novamente.') from e
    progress(stage='Lendo os cabeçalhos da planilha…', rows=0)
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    conn = None
    try:
        sheets = [wb[sheet_name]] if sheet_name and sheet_name in wb.sheetnames else wb.worksheets
        if sheet_name and sheet_name not in wb.sheetnames:
            raise ValueError(f'A aba "{sheet_name}" não foi encontrada.')
        matches, best_missing = [], list(REQUIRED)
        for ws in sheets:
            ws.reset_dimensions()
            # Procura somente cabeçalho nas primeiras 20 linhas; dados são lidos sem limite de linhas.
            for row_no, cells in enumerate(ws.iter_rows(max_row=20, values_only=True), 1):
                keys = [header_key(c) for c in cells]
                mapping = {}
                for key, label in HEADERS.items():
                    candidates = [label, *HEADER_ALIASES.get(key, [])]
                    found = next((header_key(candidate) for candidate in candidates
                                  if header_key(candidate) in keys), None)
                    if found is not None:
                        mapping[key] = keys.index(found)
                missing = REQUIRED - set(mapping)
                if len(missing) < len(best_missing):
                    best_missing = list(missing)
                if not missing:
                    if any(keys.count(header_key(HEADERS[k])) > 1 for k in REQUIRED):
                        raise ValueError('Há cabeçalhos duplicados na base. Identifique cada coluna uma única vez.')
                    matches.append((ws, row_no, mapping))
                    break
        if not matches:
            labels = ', '.join(HEADERS[k] for k in best_missing[:8])
            raise ValueError('Não localizei a base com os cabeçalhos esperados. Campos ausentes: ' + labels)
        preferred = [m for m in matches if normalize(m[0].title) in {'base dados', 'base de dados'}]
        if len(matches) > 1 and len(preferred) != 1:
            raise ValueError('Mais de uma aba contém a base. Informe o nome da aba no campo opcional da importação.')
        ws, header_row, mapping = preferred[0] if len(preferred) == 1 else matches[0]
        conn = sqlite3.connect(db_path)
        conn.execute('PRAGMA journal_mode=OFF')
        conn.execute('PRAGMA synchronous=OFF')
        conn.execute('CREATE TABLE meta (value TEXT NOT NULL)')
        schema = ', '.join(f'"{c}" {"TEXT" if c in TEXT_COLS else "REAL"}' for c in COLS)
        conn.execute(f'CREATE TABLE items ({schema})')
        insert = 'INSERT INTO items VALUES (' + ','.join('?' for _ in COLS) + ')'
        valid = invalid = blank = total = 0
        batch = []
        ws.reset_dimensions()
        for row_no, cells in enumerate(ws.iter_rows(min_row=header_row + 1,
                         max_col=max(mapping.values()) + 1, values_only=True), header_row + 1):
            if not any(v is not None for v in cells):
                blank += 1
                continue
            total += 1
            get = lambda k: cells[mapping[k]] if k in mapping and mapping[k] < len(cells) else None
            company, sku = number(get('company_id')), number(get('sku'))
            if company is None or sku is None or company <= 0 or sku <= 0 or not company.is_integer() or not sku.is_integer():
                invalid += 1
                continue
            record = {k: number(get(k)) for k in NUMERIC}
            # DDE pode ser informado pela origem ou calculado como saldo / média diária.
            if record['dde'] is None and record['qty'] is not None and record['avg'] and record['avg'] > 0:
                record['dde'] = record['qty'] / record['avg']
            record.update({k: text_value(get(k)) for k in TEXT_COLS if k in HEADERS})
            record['sku'] = str(int(sku))
            record['company_id'] = int(company)
            record['source_row'] = row_no
            prefix = re.match(r'^0*(\d{2,3})\D', record['company_name'])
            display_code = int(prefix.group(1)) if prefix else int(company)
            store_name = record.get('company_name') or f'Unidade {int(company):03d}'
            record['store'] = f'{display_code:03d} · {store_name}'
            record['supplier_brand'] = record['supplier'] + ' | ' + record['brand']
            record['season'], record['season_rule'] = classify(record)
            record['search_text'] = normalize(' '.join(record[k] for k in
                ['sku', 'product', 'store', 'supplier', 'brand', 'buyer']))
            record = calculate(record)
            batch.append(tuple(record[c] for c in COLS))
            valid += 1
            if len(batch) >= 2000:
                conn.executemany(insert, batch)
                batch.clear()
                progress(stage='Lendo a base e calculando os indicadores…', rows=valid)
        if batch:
            conn.executemany(insert, batch)
        if not valid:
            raise ValueError('A base não tem registros com códigos válidos de empresa e produto.')
        progress(stage='Conferindo a integridade e preparando os filtros…', rows=valid)
        duplicates = conn.execute('SELECT company_id,sku,COUNT(*) FROM items GROUP BY company_id,sku HAVING COUNT(*)>1 LIMIT 5').fetchall()
        if duplicates:
            examples = '; '.join(f'loja {int(r[0])}, produto {r[1]} ({r[2]} linhas)' for r in duplicates)
            raise ValueError('A base deve ter uma linha por SKU e loja. Há duplicidades: ' + examples +
                             '. Consolide-as na origem para evitar somar o estoque duas vezes. A base anterior foi preservada.')
        for c in DIMENSIONS:
            conn.execute(f'CREATE INDEX idx_{c} ON items("{c}")')
        conn.execute('CREATE INDEX idx_sku ON items(sku)')
        meta = {'filename': Path(filename or path).name, 'sheet': ws.title, 'rows': valid,
                'excluded': invalid, 'blank_rows': blank, 'source_rows': total,
                'imported_at': datetime.now().astimezone().isoformat(timespec='seconds'),
                'seconds': round(time.perf_counter() - start, 2), 'policy_days': POLICY,
                'source_totals': dict(zip(['cost', 'sale', 'qty'], conn.execute(
                    'SELECT SUM(cost),SUM(sale),SUM(qty) FROM items').fetchone()))}
        conn.execute('INSERT INTO meta VALUES (?)', (json.dumps(meta, ensure_ascii=False),))
        conn.commit()
        return meta
    finally:
        if conn:
            conn.close()
        wb.close()


DEFAULT_CRITERIA = {'low': 15, 'no_turn': 30, 'entry': 14, 'transfer_days': 14, 'weight_limit': 50}


def criteria_from(value):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError('Critérios inválidos.')
    result = {}
    for k, default in DEFAULT_CRITERIA.items():
        v = value.get(k, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or int(v) != v:
            raise ValueError('Os critérios precisam ser números inteiros.')
        if not (0 if k == 'entry' else 1) <= v <= 3650:
            raise ValueError('Os critérios precisam estar entre 1 e 3.650 dias (entrada pode ser zero).')
        result[k] = int(v)
    if result['no_turn'] <= result['low']:
        raise ValueError('O limite de sem giro deve ser maior que o limite de baixo giro.')
    if result['transfer_days'] > POLICY:
        raise ValueError('A cobertura de destino deve ser de no máximo 42 dias.')
    return result


def filters_from(value):
    if not isinstance(value, dict):
        raise ValueError('Filtros inválidos.')
    result = {}
    for k, values in value.items():
        field=k[:-5] if k.endswith('__not') else k
        if field not in set(DIMENSIONS) | {'sku','giro'} or not isinstance(values, list) or len(values) > 3000:
            raise ValueError('Filtro ou quantidade de seleções inválida.')
        if any(not isinstance(v, str) or len(v) > 2000 for v in values):
            raise ValueError('Valor de filtro inválido.')
        if values or not k.endswith('__not'):
            result[k] = list(dict.fromkeys(values))
    return result


def query_base(filters, criteria, search=''):
    where, params = [], []
    giro_filters=[]
    for k, values in filters.items():
        excluded=k.endswith('__not');field=k[:-5] if excluded else k
        if field=='giro':giro_filters.append((excluded,values));continue
        if not values:
            if not excluded:where.append('0=1')
            continue
        where.append(f'"{field}" {"NOT IN" if excluded else "IN"} ({",".join("?" for _ in values)})')
        params.extend(values)
    for word in normalize(search).split()[:12]:
        where.append('instr(search_text,?) > 0');params.append(word)
    condition=' AND '.join(where) or '1=1'
    giro_parts=[]
    for excluded,values in giro_filters:
        if not values:
            if not excluded:giro_parts.append('0=1')
        else:
            giro_parts.append('giro '+('NOT IN' if excluded else 'IN')+' ('+','.join('?' for _ in values)+')')
            params.extend(values)
    giro_where=' WHERE '+' AND '.join(giro_parts) if giro_parts else ''
    c = criteria
    # Somente inteiros previamente validados são interpolados nesta expressão.
    sql = f'''WITH scope AS (SELECT * FROM items WHERE {condition}),
    classified AS (SELECT *, CASE
        WHEN no_sale_days IS NULL OR no_sale_days<0 THEN 'Sem dados de giro'
        WHEN no_sale_days>={c['no_turn']} THEN 'Sem giro'
        WHEN no_sale_days>={c['low']} THEN 'Baixo giro'
        WHEN avg IS NULL OR avg<0 THEN 'Sem dados de giro'
        WHEN avg=0 THEN 'Sem média de venda' ELSE 'Giro recente' END AS giro,
        CASE WHEN official=1 AND (weight IS NULL OR weight<=0 OR weight/qty>{c['weight_limit']}) THEN 1 ELSE 0 END AS weight_issue
        FROM scope),
    measured AS (SELECT *,
        CASE WHEN official=1 AND giro='Sem giro' THEN 1 ELSE 0 END AS no_turn,
        CASE WHEN official=1 AND giro='Baixo giro' THEN 1 ELSE 0 END AS low,
        CASE WHEN official=1 AND giro IN ('Sem giro','Baixo giro') AND entry_days>=0
          AND entry_days<={c['entry']} AND entry_days<no_sale_days THEN 1 ELSE 0 END AS recent_weak,
        CASE WHEN official=1 AND giro IN ('Sem giro','Baixo giro') AND pending>0 THEN 1 ELSE 0 END AS pending_weak
        FROM classified {giro_where}),
    final AS (SELECT *, cost_excess*recent_weak AS recent_cost,
        cost_excess*pending_weak AS weak_pending_cost FROM measured) '''
    return sql, params


SUM_FIELDS = ['cost_excess', 'sale_potential', 'weight_excess', 'excess_qty', 'stock_cost',
              'official', 'pending_extra', 'no_turn', 'low', 'recent_weak', 'pending_weak',
              'recent_cost', 'weak_pending_cost', 'no_avg', 'no_avg_cost', 'weight_issue',
              'bad_register', 'unmeasured', 'bad_value', 'negative_stock', 'missing_numeric']
SUM_SQL = ','.join(f'COALESCE(SUM("{k}"),0) AS "{k}"' for k in SUM_FIELDS)
OCCURRENCES = {
    'official': 'official>0', 'no_turn': 'no_turn>0', 'low': 'low>0',
    'recent_weak': 'recent_weak>0', 'pending_weak': 'pending_weak>0',
    'no_avg': 'no_avg>0', 'weight_issue': 'weight_issue>0',
    'bad_register': 'bad_register>0', 'pending_extra': 'pending_extra>0',
    'unmeasured': 'unmeasured>0', 'bad_value': 'bad_value>0',
    'negative_stock': 'negative_stock>0', 'missing_numeric': 'missing_numeric>0', 'all': '1=1',
}


def dict_rows(conn, sql, params=()):
    cursor = conn.execute(sql, params)
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def report(conn, filters, criteria, group='buyer', sort='cost_excess', page=1, search='', occurrence='official'):
    if group not in DIMENSIONS or sort not in SUM_FIELDS + ['ratio']:
        raise ValueError('Visão ou ordenação inválida.')
    if occurrence not in OCCURRENCES:
        raise ValueError('Ocorrência inválida.')
    base, params = query_base(filters, criteria, search)
    totals = dict_rows(conn, base + f'SELECT COUNT(*) AS rows,{SUM_SQL},'
        'COUNT(DISTINCT CASE WHEN official=1 THEN sku END) AS excess_skus,'
        'COALESCE(SUM(cost),0) AS source_cost,COALESCE(SUM(sale),0) AS source_sale FROM final', params)[0]
    totals['ratio'] = totals['cost_excess'] / totals['stock_cost'] if totals['stock_cost'] else 0
    groups = dict_rows(conn, base + f'SELECT "{group}" AS name,{SUM_SQL},'
        'CASE WHEN SUM(stock_cost)>0 THEN SUM(cost_excess)/SUM(stock_cost) ELSE 0 END AS ratio '
        f'FROM final GROUP BY "{group}" HAVING SUM(official)>0 OR SUM(no_avg)>0 OR SUM(pending_extra)>0 '
        f'ORDER BY "{sort}" DESC,name COLLATE NOCASE', params)
    buyers = dict_rows(conn, base + f'SELECT buyer AS name,{SUM_SQL} FROM final GROUP BY buyer '
        'HAVING SUM(official)>0 OR SUM(no_avg)>0 OR SUM(pending_extra)>0 '
        'ORDER BY recent_cost DESC,cost_excess DESC,name', params)
    giro = dict_rows(conn, base + 'SELECT giro AS name,SUM(cost_excess) AS cost_excess,'
        'SUM(official) AS official FROM final GROUP BY giro ORDER BY cost_excess DESC', params)
    stores = dict_rows(conn, base + 'SELECT store AS name,SUM(cost_excess) AS cost_excess,'
        'SUM(official) AS official FROM final GROUP BY store ORDER BY cost_excess DESC', params)
    count = conn.execute(base + 'SELECT COUNT(*) FROM final WHERE ' + OCCURRENCES[occurrence], params).fetchone()[0]
    pages = max(1, math.ceil(count / 50))
    page = max(1, min(page, pages))
    order = 'pending_extra' if occurrence == 'pending_extra' else 'stock_cost' if occurrence in {'no_avg', 'negative_stock', 'missing_numeric'} else 'cost_excess'
    items = dict_rows(conn, base + 'SELECT * FROM final WHERE ' + OCCURRENCES[occurrence] +
        f' ORDER BY {order} DESC,no_sale_days DESC,sku,store LIMIT 50 OFFSET ?', params + [(page - 1) * 50])
    top5 = sum(g['cost_excess'] for g in sorted(groups, key=lambda g: g['cost_excess'], reverse=True)[:5])
    concentration = top5 / totals['cost_excess'] if totals['cost_excess'] else 0
    return {'totals': totals, 'groups': groups, 'buyers': buyers, 'giro': giro, 'stores': stores,
            'items': items, 'pagination': {'page': page, 'pages': pages, 'total': count, 'size': 50},
            'concentration': concentration, 'criteria': criteria, 'group': group, 'sort': sort,
            'filters': filters, 'search': search, 'occurrence': occurrence}


def transfers(conn, filters, criteria, search=''):
    base, params = query_base(filters, criteria, search)
    rows = dict_rows(conn, base + 'SELECT sku,product,store,buyer,qty,avg,excess_qty,cost,official '
        'FROM final WHERE excess_qty>0 OR (avg>0 AND qty>=0 AND qty<?*avg) ORDER BY sku,store',
        params + [criteria['transfer_days']])
    by_sku = {}
    for r in rows:
        by_sku.setdefault(r['sku'], []).append(r)
    result = []
    for sku, positions in by_sku.items():
        donors = sorted([r for r in positions if r['excess_qty'] > 0], key=lambda x: -x['excess_qty'])
        receivers = sorted([dict(r, demand=criteria['transfer_days'] * r['avg'] - r['qty'])
                            for r in positions if r['avg'] and r['avg'] > 0 and r['qty'] >= 0
                            and r['qty'] < criteria['transfer_days'] * r['avg']], key=lambda r: -r['demand'])
        for d in donors:
            available = d['excess_qty']
            for r in receivers:
                if r['store'] == d['store'] or r['demand'] <= 1e-9 or available <= 1e-9:
                    continue
                units = min(available, r['demand'])
                cost = units * positive(d['cost']) / d['qty']
                result.append({'sku': sku, 'product': d['product'], 'buyer': d['buyer'],
                    'origin': d['store'], 'destination': r['store'], 'qty': units, 'cost': cost})
                available -= units
                r['demand'] -= units
    result.sort(key=lambda r: (-r['cost'], r['sku']))
    return {'items': result, 'total': len(result), 'cost': sum(r['cost'] for r in result),
            'skus': len(set(r['sku'] for r in result)), 'target': criteria['transfer_days']}
