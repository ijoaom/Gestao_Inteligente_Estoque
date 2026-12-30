"""Sazonalidade inferida por termos explícitos; nunca modifica a planilha de origem."""
import re
import unicodedata

SEASONS=['Natal','Páscoa','Festas juninas','Carnaval','Halloween','Outros sazonais','Não identificado como sazonal']
RULES=[
 ('Natal',r'\b(panet|panett|panetone|panettone|chocot|chocotone|chocottone|natal|natalino|natalina|natalinos|natalinas|chester|guirlanda)\b|papai noel|arvore de natal|pisca[ -]pisca|\bperu (?:temp|temperado|cong)\b'),
 ('Páscoa',r'\b(pascoa|pascoal|pascoais|colomba)\b|ovo[s]? (?:de )?pascoa|coelho[s]? (?:de )?(?:chocolate|pascoa)|\bovo[s]? (?:de )?(?:choc|chocolate)\b'),
 ('Festas juninas',r'\b(junino|junina|juninos|juninas|sao joao|festa junina|festas juninas)\b'),
 ('Carnaval',r'\b(carnaval|carnavalesco|carnavalesca|confete|serpentina)\b'),
 ('Halloween',r'\b(halloween|dia das bruxas)\b'),
 ('Outros sazonais',r'\b(sazonal|sazonais)\b'),
]

def norm(s):return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',str(s or '')) if not unicodedata.combining(c)).lower().split())
def classify(row,overrides=None):
    if overrides and str(row.get('sku')) in overrides:return overrides[str(row['sku'])],'Ajuste manual por SKU'
    text=' | '.join(norm(row.get(k)) for k in ['product','category','subgroup','section'])
    for season,pattern in RULES:
        m=re.search(pattern,text)
        if m:return season,'Termo identificado: '+m.group(0)
    return SEASONS[-1],'Nenhum termo sazonal explícito identificado'

def migrate(conn,overrides=None):
    cols={r[1] for r in conn.execute('PRAGMA table_info(items)')}
    if 'season' not in cols:conn.execute("ALTER TABLE items ADD COLUMN season TEXT")
    if 'season_rule' not in cols:conn.execute("ALTER TABLE items ADD COLUMN season_rule TEXT")
    conn.execute('CREATE TABLE IF NOT EXISTS season_config (key TEXT PRIMARY KEY,value TEXT)')
    version=conn.execute("SELECT value FROM season_config WHERE key='rules_version'").fetchone()
    condition='season IS NULL' if version and version[0]=='2' else "(season_rule IS NULL OR season_rule<>'Ajuste manual por SKU')"
    rows=conn.execute('SELECT sku,MIN(product),MIN(category),MIN(subgroup),MIN(section) FROM items WHERE '+condition+' GROUP BY sku').fetchall()
    changes=[]
    for r in rows:
        season,rule=classify(dict(zip(['sku','product','category','subgroup','section'],r)),overrides)
        changes.append((season,rule,r[0]))
    if changes:conn.executemany('UPDATE items SET season=?,season_rule=? WHERE sku=?',changes)
    if overrides:
        conn.executemany('UPDATE items SET season=?,season_rule=? WHERE sku=?',[(v,'Ajuste manual por SKU',k) for k,v in overrides.items()])
    conn.execute("INSERT OR REPLACE INTO season_config VALUES ('rules_version','2')")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_season ON items(season)')
    conn.commit()
