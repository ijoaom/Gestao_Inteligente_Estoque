"""Consultas de navegação e textos factuais, sem serviços externos."""
from .model import query_base, dict_rows, DIMENSIONS, OCCURRENCES


def top_products(conn, filters, criteria, dimension='buyer', count=5, search='', occurrence='official'):
    if dimension not in {'buyer', 'manager'} or type(count) is not int or count not in {5,10}:
        raise ValueError('Selecione comprador ou gerência e Top 5 ou Top 10.')
    if occurrence not in OCCURRENCES:
        raise ValueError('Ocorrência inválida.')
    base, params = query_base(filters, criteria, search)
    metric = 'stock_cost' if occurrence == 'no_avg' else 'pending_extra' if occurrence == 'pending_extra' else 'cost_excess'
    rows = dict_rows(conn, base + f''', aggregated AS (
        SELECT "{dimension}" AS entity,sku,MIN(product) AS product,
        SUM(cost_excess) AS cost_excess,SUM(sale_potential) AS sale_potential,
        SUM({metric}) AS metric, SUM(official) AS official,
        COUNT(DISTINCT store) AS stores,MAX(no_sale_days) AS max_days,
        SUM(recent_weak) AS recent_weak,SUM(pending_weak) AS pending_weak
        FROM final WHERE {OCCURRENCES[occurrence]} GROUP BY "{dimension}",sku), ranked AS (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY entity ORDER BY metric DESC,sku) AS rank
        FROM aggregated)
        SELECT * FROM ranked WHERE rank<=? ORDER BY entity,rank''', params+[count])
    totals = dict_rows(conn,base+f'SELECT "{dimension}" AS entity,SUM({metric}) AS metric,'
        'SUM(cost_excess) AS cost_excess,COUNT(DISTINCT sku) AS skus '
        f'FROM final WHERE {OCCURRENCES[occurrence]} GROUP BY "{dimension}" ORDER BY metric DESC,entity',params)
    lookup={r['entity']:[] for r in totals}
    for row in rows:
        lookup[row['entity']].append(row)
    for t in totals:
        t['items']=lookup[t['entity']]
        t['top_value']=sum(r['metric'] for r in t['items'])
        t['share']=t['top_value']/t['metric'] if t['metric'] else 0
    return {'groups':totals,'count':count,'dimension':dimension,'metric':metric,'occurrence':occurrence}


def visual_data(conn, filters, criteria, search=''):
    base, params=query_base(filters,criteria,search)
    matrix=dict_rows(conn,base+'SELECT store,manager,SUM(cost_excess) AS value,SUM(official) AS positions '
                    'FROM final GROUP BY store,manager ORDER BY store,manager',params)
    actions=dict_rows(conn,base+'''SELECT
        COALESCE(SUM(CASE WHEN pending_weak=1 THEN pending_extra ELSE 0 END),0) AS weak_pending_extra,
        COALESCE(SUM(CASE WHEN pending_weak=1 THEN cost_excess ELSE 0 END),0) AS pending_stock,
        COALESCE(SUM(recent_weak),0) AS recent_count FROM final''',params)[0]
    return {'matrix':matrix,'actions':actions}


def detail_data(conn, filters, criteria, field=None, value=None, sku=None, count=10, search='', occurrence='official'):
    if field is not None:
        if field not in DIMENSIONS or not isinstance(value,str):
            raise ValueError('Detalhe de grupo inválido.')
        # O grupo clicado é uma interseção com o recorte, nunca amplia filtros existentes.
        if field in filters and value not in filters[field]:
            raise ValueError('O grupo não pertence ao recorte selecionado.')
        filters={**filters,field:[value]}
    if type(count) is not int or count not in {5,10} or occurrence not in OCCURRENCES:
        raise ValueError('Detalhe inválido.')
    base,params=query_base(filters,criteria,search)
    condition=OCCURRENCES[occurrence]
    if sku is not None:
        if not isinstance(sku,str) or not sku.isdigit() or len(sku)>30:
            raise ValueError('SKU inválido.')
        condition+=' AND sku=?'
        params=params+[sku]
    aggregate='''SUM(cost_excess) AS cost_excess,SUM(sale_potential) AS sale_potential,
        SUM(official) AS official,COUNT(DISTINCT sku) AS skus,SUM(pending_extra) AS pending_extra,
        SUM(stock_cost) AS stock_cost,SUM(recent_weak) AS recent_weak,SUM(pending_weak) AS pending_weak'''
    totals=dict_rows(conn,base+'SELECT '+aggregate+' FROM final WHERE '+condition,params)[0]
    totals={k:(v or 0) for k,v in totals.items()}
    metric='stock_cost' if occurrence=='no_avg' else 'pending_extra' if occurrence=='pending_extra' else 'cost_excess'
    products=dict_rows(conn,base+f'SELECT sku,MIN(product) AS product,SUM({metric}) AS metric,'
        'SUM(cost_excess) AS cost_excess,SUM(sale_potential) AS sale_potential,'
        'COUNT(DISTINCT store) AS stores,MAX(no_sale_days) AS max_days '
        'FROM final WHERE '+condition+' GROUP BY sku ORDER BY metric DESC,sku LIMIT ?',params+[count])
    stores=dict_rows(conn,base+f'SELECT store AS name,SUM({metric}) AS metric,SUM(official) AS official '
        'FROM final WHERE '+condition+' GROUP BY store ORDER BY metric DESC,name',params)
    positions=[]
    if sku:
        positions=dict_rows(conn,base+'SELECT * FROM final WHERE '+condition+' ORDER BY cost_excess DESC,store',params)
        for r in positions:r.pop('search_text',None)
    return {'field':field,'value':value,'sku':sku,'filters':filters,'totals':totals,
            'products':products,'stores':stores,'positions':positions,'count':count,'metric':metric,'occurrence':occurrence}


def rich_analysis(conn,filters,criteria,search='',count=10,include_transfers=False):
    from .model import transfers
    from .geography import map_data
    base,params=query_base(filters,criteria,search)
    aggregates='''COALESCE(SUM(cost_excess),0) AS cost_excess,COALESCE(SUM(sale_potential),0) AS sale_potential,
        COALESCE(SUM(official),0) AS official,COALESCE(SUM(stock_cost),0) AS stock_cost,
        COALESCE(SUM(recent_weak),0) AS recent_weak,COALESCE(SUM(low),0) AS low,
        COALESCE(SUM(no_turn),0) AS no_turn,COALESCE(SUM(pending_extra),0) AS pending_extra'''
    result={}
    for key in ['store','buyer','manager']:
        rows=dict_rows(conn,base+f'SELECT "{key}" AS name,{aggregates} FROM final GROUP BY "{key}" ORDER BY cost_excess DESC,name',params)
        for r in rows:r['ratio']=r['cost_excess']/r['stock_cost'] if r['stock_cost'] else 0
        result[key]=rows
    products=dict_rows(conn,base+'''SELECT sku,MIN(product) AS product,MIN(brand) AS brand,
        SUM(cost_excess) AS cost_excess,SUM(sale_potential) AS sale_potential,
        SUM(weight_excess) AS weight_excess,SUM(excess_qty) AS excess_qty,
        COUNT(DISTINCT store) AS stores,SUM(official) AS official
        FROM final WHERE official=1 GROUP BY sku ORDER BY cost_excess DESC,sku LIMIT ?''',params+[count])
    result['products']=products
    fields='sku,product,store,buyer,manager,no_sale_days,entry_days,dde,qty,excess_qty,cost_excess,sale_potential,pending,pending_extra,season'
    result['alerts']={key:dict_rows(conn,base+'SELECT '+fields+' FROM final WHERE '+key+'>0 ORDER BY cost_excess DESC,sku,store LIMIT ?',params+[count]) for key in ['no_turn','low','recent_weak','pending_weak']}
    result['positions']=dict_rows(conn,base+'SELECT '+fields+' FROM final WHERE official=1 ORDER BY cost_excess DESC,sku,store LIMIT ?',params+[count])
    result['seasons']=dict_rows(conn,base+'SELECT season AS name,COUNT(*) AS positions,SUM(official) AS official,SUM(cost_excess) AS cost_excess FROM final GROUP BY season ORDER BY cost_excess DESC',params)
    result['map']=map_data(result['store'])
    if include_transfers:
        simulation=transfers(conn,filters,criteria,search)
        simulation['items']=simulation['items'][:count]
        result['simulation']=simulation
    return result


def executive_summary(data,count=5,focus='buyer'):
    """Narrativa factual em português. Foco independente do gráfico e sem verbos de ordem."""
    if focus not in {'buyer','manager'}:raise ValueError('Escolha resumo por carteira ou gerência.')
    def cash(v):return 'R$ '+f'{v or 0:,.2f}'.replace(',','§').replace('.',',').replace('§','.')
    def num(v):return f'{v or 0:,.0f}'.replace(',','.')
    def percent(v):return f'{100*v:.1f}'.replace('.',',')+'%'
    t=data['totals'];a=data.get('analysis',{})
    if not t['rows']:return ['Nesta atualização, a combinação de filtros não contém registros. O resumo fica disponível quando houver dados no recorte.']
    stores=[r for r in a.get('store',data.get('stores',[])) if r['official']>0]
    lines=[f"Nesta atualização, temos {cash(t['cost_excess'])} de excesso a preço de custo e {cash(t['sale_potential'])} de venda potencial. Esse estoque está distribuído em {num(t['excess_skus'])} produtos e {num(t['official'])} posições SKU-loja, representando {percent(t['ratio'])} do custo do saldo positivo no recorte."]
    entities=[r for r in a.get(focus,data['groups'] if data.get('group')==focus else []) if r['cost_excess']>0]
    noun='carteira' if focus=='buyer' else 'gerência'
    if len(entities)>1:
        first=entities[0];share=first['cost_excess']/t['cost_excess'] if t['cost_excess'] else 0
        paragraph=f"A {noun} {first['name']} se destaca com {cash(first['cost_excess'])}, ou {percent(share)} do excesso a custo."
        if len(entities)>1:
            second=entities[1];paragraph+=f" Na sequência aparece {second['name']}, com {cash(second['cost_excess'])}."
        lines.append(paragraph)
    elif focus=='manager':
        buyers=[r for r in a.get('buyer',[]) if r['cost_excess']>0]
        if len(buyers)>1:
            lines.append(f"Nesta gerência, a maior exposição está na carteira {buyers[0]['name']} ({cash(buyers[0]['cost_excess'])}).")
    products=a.get('products',[])
    if products:
        highlights=products[:2]
        names=' e '.join(r['product']+' (SKU '+r['sku']+')' for r in highlights)
        combined=sum(r['cost_excess'] for r in highlights)
        lines.append(f"Entre os produtos, {names} {'concentra' if len(highlights)==1 else 'concentram'} {cash(combined)} de custo excedente. "+(f"Juntos, representam {percent(combined/t['cost_excess'])} da exposição do recorte." if t['cost_excess'] else ''))
    if stores:
        first=max(stores,key=lambda r:r['cost_excess']);paragraph=f"Entre as lojas, {first['name']} tem a maior exposição financeira, com {cash(first['cost_excess'])}."
        ratios=[r for r in stores if r.get('stock_cost',0)>0]
        if ratios:
            high=max(ratios,key=lambda r:r.get('ratio',0))
            if high['name']!=first['name']:paragraph+=f" Já {high['name']} apresenta o maior peso relativo do excesso no próprio estoque ({percent(high['ratio'])})."
        lines.append(paragraph)
    if t['no_turn'] or t['low'] or t['recent_weak']:
        paragraph=f"O giro também chama atenção: {num(t['no_turn'])} posições estão sem giro e {num(t['low'])} com baixo giro, pelos limites configurados."
        if t['recent_weak']:paragraph+=f" Mesmo com giro fraco, {num(t['recent_weak'])} posições tiveram entrada nos últimos {data['criteria']['entry']} dias, depois da última venda, somando {cash(t['recent_cost'])} de excesso a custo. Essas entradas podem incluir transferências."
        lines.append(paragraph)
    return lines
