import base64, io, json, os, re, secrets, time, urllib.request, zipfile
from urllib.parse import urlsplit
from openpyxl import Workbook, load_workbook

MAX_ROWS=2000
MAX_BYTES=2_000_000
MAX_AI=5
HEADERS=('URL','目的')
PURPOSE='資料請求'
FIELDS=('company','name','email','subject','message')
# Built-in QA fixtures only. No connection to any recipient.
CATALOG={
 **{f'org{i:03}.example.test': ('known' if i<=55 else 'ambiguous' if i<=80 else 'blocked' if i<=90 else 'unconfirmed', f'org{i:03}') for i in range(1,101)},
 'alias.example.test':('known','org001'),
}
LABELS={'お問い合わせ概要':'subject','ご相談の詳細':'message'}
def workbook(headers, rows):
    w=Workbook(); sh=w.active
    for row in [list(headers),*rows]:
        sh.append([str(x) if x is not None else '' for x in row])
        for c in sh[sh.max_row]: c.data_type='s'
    sh.freeze_panes='A2'
    sh.auto_filter.ref=sh.dimensions
    for col in sh.columns:
        sh.column_dimensions[col[0].column_letter].width=min(60,max(14,max(len(str(c.value)) for c in col)+3))
    b=io.BytesIO();w.save(b);return b.getvalue()
def template():
    return workbook(HEADERS,[[f'https://org{i:03}.example.test',PURPOSE] for i in range(1,101)])
def read_xlsx(data):
    if not 0<len(data)<=MAX_BYTES: raise ValueError('Excelは2 MB以内にしてください。')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            zs=z.infolist()
            if len(zs)>80 or sum(x.file_size for x in zs)>12_000_000 or any('externallinks' in x.filename.lower() or x.filename.lower().endswith('.bin') for x in zs):
                raise ValueError('非対応のExcelです。')
        w=load_workbook(io.BytesIO(data),read_only=True,data_only=False,keep_links=False)
    except Exception as e: raise ValueError('安全に読み取れる .xlsx を指定してください。') from e
    try:
        if len(w.worksheets)!=1: raise ValueError('シートは1枚にしてください。')
        sh=w.active
        if sh.sheet_state!='visible' or (sh.max_column or 0)>8 or (sh.max_row or 0)>MAX_ROWS+1: raise ValueError('表の範囲が上限を超えています。')
        # Streaming XML dimensions are not trusted as row/column limits.
        sh.reset_dimensions()
        it=sh.iter_rows(min_col=1,max_col=8)
        h=next(it,())
        headings=tuple(str(c.value or '').strip() for c in h)
        if tuple(x for x in headings if x)!=HEADERS or headings[:2]!=HEADERS: raise ValueError('1行目のA列をURL、B列を目的にしてください。')
        result=[]
        for i,row in enumerate(it,2):
            if i>MAX_ROWS+1: raise ValueError('2,000行以内にしてください。')
            vals=[c.value for c in row]
            if not any(v is not None for v in vals): continue
            if any(c.data_type=='f' for c in row) or any(v is not None for v in vals[2:]) or any(v is not None and (not isinstance(v,str) or len(v)>2048) for v in vals[:2]):
                raise ValueError(f'{i}行目：数式や追加列、文字以外の入力は非対応です。')
            result.append((i,(vals[0] or '').strip(),(vals[1] or '').strip()))
        if not result: raise ValueError('URLを入力してください。')
        return result
    finally: w.close()
def clean_host(url):
    try:
        if any(c.isspace() or ord(c)<33 for c in url) or len(url)>550 or '\\' in url: return None
        x=urlsplit(url)
        if x.scheme!='https' or x.username or x.password or x.port not in (None,443) or not x.hostname: return None
        h=x.hostname.lower().rstrip('.')
        if not re.fullmatch(r'[a-z0-9.-]+',h): return None
        return h
    except ValueError: return None
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def google_map(labels):
    key=os.getenv('GOOGLE_API_KEY')
    model=os.getenv('GOOGLE_DECISION_MODEL','')
    if not key or not re.fullmatch(r'[A-Za-z0-9_-]{1,90}',model): return None
    # Only fixed mock schema labels/codes; never a workbook URL, message, recipient or profile.
    payload={'contents':[{'parts':[{'text':json.dumps({'task':'Return a JSON object mapping every label to a unique field code. Use null when unsure. Do not invent keys.','labels':labels,'allowed_codes':FIELDS},ensure_ascii=False)}]}],'generationConfig':{'temperature':0,'maxOutputTokens':256,'responseMimeType':'application/json'}}
    req=urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','x-goog-api-key':key})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=4) as f: res=json.loads(f.read(50_000))
        c=res['candidates'][0]
        return json.loads(c['content']['parts'][0]['text']) if c.get('finishReason')=='STOP' else None
    except Exception: return None
def validate_mapping(x):
    return isinstance(x,dict) and x==LABELS
def evaluate(rows, limit=100, decisions=0, mapping_fn=None, strategy='mixed', time_limit_s=14):
    start=time.monotonic()
    out=[]; candidates=[]; seen=set(); calls=0; mapping=None; attempted=0
    if strategy not in ('rules','mixed','all'): raise ValueError('不正な比較方式')
    for i,url,purpose in rows:
        rec={'row':i,'url':url,'purpose':purpose,'status':'','reason':'','receipt':''}
        out.append(rec)
        h=clean_host(url)
        gate=CATALOG.get(h)
        if not h: rec.update(status='対象外',reason='無効なHTTPS URL')
        elif not gate or purpose!=PURPOSE or gate[0]=='blocked': rec.update(status='対象外',reason='この目的で許可済みの模擬窓口ではない')
        elif gate[1] in seen: rec.update(status='重複',reason='同一企業のため追加処理しない')
        else:
            seen.add(gate[1]); candidates.append((gate[0],i,rec))
    order={'known':0,'ambiguous':1,'unconfirmed':2}
    for route,i,rec in sorted(candidates,key=lambda a:(order[a[0]],a[1])):
        if strategy=='rules' and route=='ambiguous': rec.update(status='要確認',reason='入力欄が曖昧'); continue
        if attempted>=limit or time.monotonic()-start>=time_limit_s: rec.update(status='未処理',reason='処理枠または時間上限');continue
        if route=='ambiguous' and mapping is not True:
            if mapping is None and mapping_fn and calls<decisions:
                calls+=1
                try: mapping=validate_mapping(mapping_fn(list(LABELS)))
                except Exception: mapping=False
            if mapping is not True: rec.update(status='要確認',reason='欄の判定ができない');continue
        if strategy=='all' and route!='ambiguous':
            if calls>=decisions or not mapping_fn: rec.update(status='未処理',reason='モデル呼び出し枠');continue
            calls+=1
            try: ok=validate_mapping(mapping_fn(list(LABELS)))
            except Exception: ok=False
            if not ok: rec.update(status='要確認',reason='欄の判定ができない');continue
        attempted+=1
        if route=='unconfirmed': rec.update(status='結果不明',reason='模擬受付番号なし。再送しない')
        else: rec.update(status='模擬確認済み',reason='模擬窓口の受付番号あり',receipt='TEST-'+secrets.token_hex(6))
    summary={s:sum(r['status']==s for r in out) for s in ('模擬確認済み','要確認','対象外','重複','結果不明','未処理')}
    return {'rows':out,'counts':summary,'ai_calls':calls,'attempts':attempted,'ms':round((time.monotonic()-start)*1000),'real_sends':0}
def result_excel(r):
    return workbook(('行','URL','目的','状態','理由','模擬受付番号'),[[x[k] for k in ('row','url','purpose','status','reason','receipt')] for x in r['rows']])
def compare():
    rows=read_xlsx(template())
    result={}
    for mode in ('rules','mixed','all'):
        r=evaluate(rows,limit=100,decisions=5,mapping_fn=lambda _:LABELS,strategy=mode)
        result[mode]={k:r[k] for k in ('counts','ai_calls','attempts','real_sends')}
    return result
