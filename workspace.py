"""Invite-only workspace. No upload URL is ever fetched."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib, hmac, json, os, re, sqlite3, uuid
from delivery import route_for, submit
from dispatch import CATALOG, LABELS, PURPOSE, clean_host, google_map, validate_mapping

SCHEMA="""
CREATE TABLE IF NOT EXISTS fd_profile (
 tenant TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fd_permits (
 tenant TEXT NOT NULL, host TEXT NOT NULL, org TEXT NOT NULL,
 purpose TEXT NOT NULL, evidence TEXT NOT NULL, expires TEXT NOT NULL,
 enabled INTEGER NOT NULL, PRIMARY KEY (tenant,host,purpose)
);
CREATE TABLE IF NOT EXISTS fd_campaign (
 tenant TEXT NOT NULL, id TEXT NOT NULL, created TEXT NOT NULL,
 payload TEXT NOT NULL, input_rows TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'simulation',
 PRIMARY KEY (tenant,id)
);
CREATE TABLE IF NOT EXISTS fd_attempt (
 tenant TEXT NOT NULL, org TEXT NOT NULL, purpose TEXT NOT NULL,
 campaign TEXT NOT NULL, run_row INTEGER NOT NULL, state TEXT NOT NULL,
 reason TEXT NOT NULL, receipt TEXT NOT NULL, updated TEXT NOT NULL,
 PRIMARY KEY (tenant,org,purpose)
);
CREATE TABLE IF NOT EXISTS fd_result (
 tenant TEXT NOT NULL, campaign TEXT NOT NULL, run_row INTEGER NOT NULL,
 state TEXT NOT NULL, reason TEXT NOT NULL, updated TEXT NOT NULL,
 PRIMARY KEY (tenant,campaign,run_row)
);
CREATE TABLE IF NOT EXISTS fd_live_day (
 tenant TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
 PRIMARY KEY (tenant,day)
);
CREATE TABLE IF NOT EXISTS fd_ai_day (
 tenant TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
 PRIMARY KEY (tenant,day)
);
CREATE TABLE IF NOT EXISTS fd_decision_cache (
 tenant TEXT NOT NULL, model TEXT NOT NULL, schema_id TEXT NOT NULL,
 PRIMARY KEY (tenant,model,schema_id)
);
"""
def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def tenant_for(token):
    raw=os.getenv('FD_WORKSPACES_JSON','')
    if not raw: return 'local-demo' if not os.getenv('VERCEL') else None
    try: entries=json.loads(raw)
    except ValueError: return None
    if not isinstance(entries,dict) or not isinstance(token,str) or not 24<=len(token)<=256: return None
    token_hash=hashlib.sha256(token.encode()).hexdigest()
    for tenant,digest in entries.items():
        if re.fullmatch(r'[a-zA-Z0-9_-]{1,48}',tenant) and isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest):
            if hmac.compare_digest(token_hash,digest):return tenant
    return None
def sql(c,q,args=()):
    return c.execute(q.replace('?', '%s') if not isinstance(c,sqlite3.Connection) else q,args)
@contextmanager
def db(write=False):
    url=os.getenv('FD_DATABASE_URL','')
    if url:
        if not url.startswith(('postgresql://','postgres://')): raise RuntimeError('DB configuration invalid')
        import psycopg
        conn=psycopg.connect(url,connect_timeout=4)
    elif os.getenv('VERCEL'): raise RuntimeError('永続ストレージが未設定です。')
    else:
        conn=sqlite3.connect(os.getenv('FD_SQLITE','formdispatch.sqlite3'),timeout=10)
    try:
        if isinstance(conn,sqlite3.Connection):
            if write: conn.execute('BEGIN IMMEDIATE')
            for stmt in SCHEMA.split(';'):
                if stmt.strip():conn.execute(stmt)
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally: conn.close()
def init_db():
    with db(True) as c:
        if not isinstance(c,sqlite3.Connection):
            for stmt in SCHEMA.split(';'):
                if stmt.strip():c.execute(stmt)
def check_text(x,k,n):
    v=x.get(k,'')
    if not isinstance(v,str) or not v.strip() or len(v)>n or len(v.encode())>4*n:
        raise ValueError(k+' の入力を確認してください。')
    return v.strip()
def save_profile(tenant,p):
    v={k:check_text(p,k,n) for k,n in [('company',100),('name',100),('email',200),('subject',200),('message',3000)]}
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',v['email']):raise ValueError('メール形式を確認してください。')
    with db(True) as c:
        sql(c,'INSERT INTO fd_profile VALUES (?,?) ON CONFLICT(tenant) DO UPDATE SET payload=excluded.payload',(tenant,json.dumps(v,ensure_ascii=False)))
    return {'saved':True}
def save_permit(tenant,p):
    url=check_text(p,'url',550); h=clean_host(url)
    org=check_text(p,'org',80); purpose=check_text(p,'purpose',64); evidence=check_text(p,'evidence',500); expiry=check_text(p,'expires',10)
    if not h or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',org): raise ValueError('HTTPS URL と企業IDを確認してください。')
    if h in CATALOG and (org!=CATALOG[h][1] or purpose!=PURPOSE or CATALOG[h][0]=='blocked'):
        raise ValueError('この架空窓口の企業ID・用途・許可状態は変更できません。')
    try:d=datetime.strptime(expiry,'%Y-%m-%d').date()
    except ValueError:raise ValueError('期限はYYYY-MM-DDで入力してください。')
    if d.isoformat()!=expiry:raise ValueError('期限はYYYY-MM-DDで入力してください。')
    enabled=p.get('enabled',True)
    if type(enabled) is not bool:raise ValueError('許可状態が不正です。')
    with db(True) as c:
        found=sql(c,'SELECT org FROM fd_permits WHERE tenant=? AND host=? AND purpose=?',(tenant,h,purpose)).fetchone()
        if found and found[0]!=org:raise ValueError('企業IDの変更は二重処理防止のためできません。')
        sql(c,'INSERT INTO fd_permits VALUES (?,?,?,?,?,?,?) ON CONFLICT(tenant,host,purpose) DO UPDATE SET evidence=excluded.evidence,expires=excluded.expires,enabled=excluded.enabled',(tenant,h,org,purpose,evidence,expiry,int(enabled)))
    return {'saved':True}
def seed(tenant):
    for h,(state,org) in CATALOG.items():
        if state!='blocked':save_permit(tenant,{'url':'https://'+h,'org':org,'purpose':PURPOSE,'evidence':'架空試験専用','expires':'2099-12-31'})
    return {'seeded':True}
def overview(tenant):
    with db() as c:
        p=sql(c,'SELECT payload FROM fd_profile WHERE tenant=?',(tenant,)).fetchone()
        w=sql(c,'SELECT host,org,purpose,expires,enabled FROM fd_permits WHERE tenant=? ORDER BY host LIMIT 250',(tenant,)).fetchall()
        a=sql(c,'SELECT id,created,approved FROM fd_campaign WHERE tenant=? ORDER BY created DESC,id LIMIT 50',(tenant,)).fetchall()
    return {'profile_exists':bool(p),'permits':w,'campaigns':a,'live_enabled':os.getenv('FD_LIVE_ENABLED')=='1'}
def create_campaign(tenant,rows,mode='simulation'):
    if mode not in ('simulation','live'):raise ValueError('実行モードが不正です。')
    if mode=='live' and os.getenv('FD_LIVE_ENABLED')!='1':raise ValueError('実送信は無効です。')
    if not 1<=len(rows)<=250:raise ValueError('保存版は1回250行以内です。')
    i=uuid.uuid4().hex
    with db(True) as c:
        p=sql(c,'SELECT payload FROM fd_profile WHERE tenant=?',(tenant,)).fetchone()
        if not p:raise ValueError('送信元と文面を先に登録してください。')
        sql(c,'INSERT INTO fd_campaign(tenant,id,created,payload,input_rows,mode) VALUES (?,?,?,?,?,?)',(tenant,i,now(),p[0],json.dumps(rows,ensure_ascii=False),mode))
    return {'campaign':i}
def approve(tenant,i,confirmation=''):
    if mode_for(tenant,i)=='live' and (confirmation!='実送信を承認' or os.getenv('FD_LIVE_ENABLED')!='1'):
        raise ValueError('実送信には固定済みの宛先・文面を確認して明示承認してください。')
    with db(True) as c:
        r=sql(c,'UPDATE fd_campaign SET approved=1 WHERE tenant=? AND id=?',(tenant,i))
        if r.rowcount!=1:raise ValueError('キャンペーンが見つかりません。')
    return {'approved':True}
def pending_campaign(tenant,i):
    with db() as c:
        p=sql(c,'SELECT payload,input_rows,approved FROM fd_campaign WHERE tenant=? AND id=?',(tenant,i)).fetchone()
    if not p:raise ValueError('キャンペーンが見つかりません。')
    return json.loads(p[0]),json.loads(p[1]),bool(p[2])
def reserve_decision(tenant,daily_cap=5):
    if type(daily_cap) is not int or not 1<=daily_cap<=25:return False
    with db(True) as c:
        return bool(sql(c,'INSERT INTO fd_ai_day VALUES (?,?,1) ON CONFLICT(tenant,day) DO UPDATE SET calls=fd_ai_day.calls+1 WHERE fd_ai_day.calls < ? RETURNING calls',(tenant,now()[:10],daily_cap)).fetchone())
def decide(tenant,allow,mapper=google_map,daily_cap=5):
    model=os.getenv('GOOGLE_DECISION_MODEL','')
    if not model:return 'off'
    with db() as c:
        hit=sql(c,'SELECT 1 FROM fd_decision_cache WHERE tenant=? AND model=? AND schema_id=?',(tenant,model,'fixture-v1')).fetchone()
    if hit:return 'cache'
    if not allow or not reserve_decision(tenant,daily_cap):return 'off'
    if not validate_mapping(mapper(list(LABELS))):return 'held'
    with db(True) as c:sql(c,'INSERT INTO fd_decision_cache VALUES (?,?,?) ON CONFLICT DO NOTHING',(tenant,model,'fixture-v1'))
    return 'ai'
def claim(tenant,h,purpose,campaign,row,mode='simulation'):
    key_purpose=purpose if mode=='simulation' else 'live:'+purpose
    with db(True) as c:
        p=sql(c,'SELECT org,expires,enabled FROM fd_permits WHERE tenant=? AND host=? AND purpose=?',(tenant,h,purpose)).fetchone()
        if not p or p[1]<now()[:10] or not p[2]:return None,'許可未確認または失効'
        org=p[0]
        x=sql(c,'INSERT INTO fd_attempt VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING org',(tenant,org,key_purpose,campaign,row,'結果不明','処理開始。受付証跡が出るまで再実行不可。','',now())).fetchone()
        if not x:return None,'同一企業・目的は処理済みまたは照合中'
        if mode=='live':
            limit=os.getenv('FD_LIVE_DAILY_LIMIT','3')
            cap=int(limit) if re.fullmatch(r'[0-9]{1,2}',limit) else 0
            q=sql(c,'INSERT INTO fd_live_day VALUES (?,?,1) ON CONFLICT(tenant,day) DO UPDATE SET calls=fd_live_day.calls+1 WHERE fd_live_day.calls < ? RETURNING calls',(tenant,now()[:10],cap)) if 1<=cap<=25 else None
            if q is None or not q.fetchone():
                sql(c,'DELETE FROM fd_attempt WHERE tenant=? AND org=? AND purpose=? AND campaign=? AND run_row=?',(tenant,org,key_purpose,campaign,row))
                return None,'本日の実送信試行枠に達しました。'
    return org,''
def finish(tenant,org,purpose,campaign,row,receipt,mode='simulation'):
    key_purpose=purpose if mode=='simulation' else 'live:'+purpose
    with db(True) as c:
        q=sql(c,'UPDATE fd_attempt SET state=?,reason=?,receipt=?,updated=? WHERE tenant=? AND org=? AND purpose=? AND campaign=? AND run_row=? AND state=?',('模擬確認済み' if mode=='simulation' else '送信確認済み','窓口の受付番号を確認',receipt,now(),tenant,org,key_purpose,campaign,row,'結果不明'))
        if q.rowcount!=1:raise RuntimeError('Receipt not committed')
def campaign_result(tenant,i):
    p,rows,approved=pending_campaign(tenant,i)
    with db() as c:
        h=sql(c,'SELECT run_row,state,reason,receipt FROM fd_attempt WHERE tenant=? AND campaign=?',(tenant,i)).fetchall()
        notes=sql(c,'SELECT run_row,state,reason FROM fd_result WHERE tenant=? AND campaign=?',(tenant,i)).fetchall()
    m={int(x[0]):(*x[1:],'') for x in notes}
    m.update({int(x[0]):x[1:] for x in h})
    return {'approved':approved,'campaign':i,'mode':mode_for(tenant,i),'message_preview':p,'rows':[{'row':r,'url':url,'purpose':purpose,'status':m.get(r,('未処理',))[0],'reason':m.get(r,('',''))[1],'receipt':m.get(r,('','',''))[2]} for r,url,purpose in rows]}
def mode_for(tenant,i):
    with db() as c:
        p=sql(c,'SELECT mode FROM fd_campaign WHERE tenant=? AND id=?',(tenant,i)).fetchone()
        if not p:raise ValueError('キャンペーンが見つかりません。')
        return p[0]
def execute_live(tenant,i,profile,rows,limit):
    if os.getenv('FD_LIVE_ENABLED')!='1':raise ValueError('実送信は無効です。')
    m={x['row'] for x in campaign_result(tenant,i)['rows'] if x['status'] in ('送信確認済み','結果不明')}
    sent=0; attempts=0
    for row,url,purpose in rows:
        if row in m or attempts>=min(limit,3):continue
        h=clean_host(url)
        route=route_for(tenant,h,purpose) if h and not h.endswith('.test') else None
        reason='受信先の自動受付許可・接続設定が確認されていません。'
        if route:
            org,reason=claim(tenant,h,purpose,i,row,'live')
            if org:
                attempts+=1
                receipt=submit(route,{**profile,'purpose':purpose},i+'-'+str(row))
                if receipt:
                    finish(tenant,org,purpose,i,row,receipt,'live');sent+=1
                continue
        with db(True) as c:
            sql(c,'INSERT INTO fd_result VALUES (?,?,?,?,?,?) ON CONFLICT(tenant,campaign,run_row) DO UPDATE SET state=excluded.state,reason=excluded.reason,updated=excluded.updated',(tenant,i,row,'保留',reason,now()))
    return {**campaign_result(tenant,i),'new_attempts':attempts,'real_sends':sent,'decision':'not_needed'}
def execute(tenant,i,ai=False,mapper=google_map,limit=250):
    profile,rows,approved=pending_campaign(tenant,i)
    if not approved:raise ValueError('先にこのキャンペーンを承認してください。')
    if mode_for(tenant,i)=='live':return execute_live(tenant,i,profile,rows,limit)
    existing={x['row']:x for x in campaign_result(tenant,i)['rows'] if x['status'] in ('模擬確認済み','結果不明')}
    result=[]; used=0; decision=None
    priority={'known':0,'ambiguous':1,'unconfirmed':2,'blocked':3}
    for row,url,purpose in sorted(rows,key=lambda r:priority.get(CATALOG.get(clean_host(r[1]),('',))[0],4)):
        if row in existing:result.append(existing[row]);continue
        h=clean_host(url); gate=CATALOG.get(h)
        status,reason,receipt='対象外','実在窓口への実行はこの環境では無効',''
        if gate and gate[0]!='blocked' and purpose==PURPOSE:
            if used>=limit:status,reason='未処理','1回の実行上限'
            elif gate[0]=='ambiguous' and (decision or 'off') not in ('cache','ai'):
                if decision is None:decision=decide(tenant,ai,mapper)
                if decision not in ('cache','ai'):reason='Decision判定なし、または結果が不十分';status='要確認'
            if used<limit and (gate[0]!='ambiguous' or decision in ('cache','ai')):
                org,reason=claim(tenant,h,purpose,i,row)
                if not org:status='保留'
                else:
                    used+=1
                    if gate[0]=='unconfirmed':status,reason='結果不明','受付番号なし。自動で再実行しません。'
                    else:
                        receipt='TEST-'+uuid.uuid4().hex[:16];finish(tenant,org,purpose,i,row,receipt)
                        status,reason='模擬確認済み','架空窓口の受付番号を確認'
        result.append({'row':row,'url':url,'purpose':purpose,'status':status,'reason':reason,'receipt':receipt})
    with db(True) as c:
        for x in result:
            if x['status'] not in ('未処理','模擬確認済み','結果不明'):
                sql(c,'INSERT INTO fd_result VALUES (?,?,?,?,?,?) ON CONFLICT(tenant,campaign,run_row) DO UPDATE SET state=excluded.state,reason=excluded.reason,updated=excluded.updated',(tenant,i,x['row'],x['status'],x['reason'],now()))
    canonical=campaign_result(tenant,i)['rows']
    return {'campaign':i,'rows':canonical,'new_attempts':used,'real_sends':0,'decision':decision or 'not_needed'}

def create_demo(tenant):
    """Create one sample batch without overwriting a customer's saved profile."""
    batch=uuid.uuid4().hex
    rows=[]
    profile={'company':'架空株式会社','name':'検証担当','email':'demo@example.test','subject':'資料請求（模擬）','message':'これは実在企業に送信されない試験用の文面です。'}
    with db(True) as c:
        for offset,num in enumerate((1,56,91),start=2):
            host=f'org{num:03}.example.test';org=f'org{num:03}'
            sql(c,'INSERT INTO fd_permits VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',(tenant,host,org,PURPOSE,'架空試験専用','2099-12-31',1))
            rows.append((offset,'https://'+host,PURPOSE))
        sql(c,'INSERT INTO fd_campaign(tenant,id,created,payload,input_rows,mode) VALUES (?,?,?,?,?,?)',(tenant,batch,now(),json.dumps(profile,ensure_ascii=False),json.dumps(rows,ensure_ascii=False),'simulation'))
    return {'campaign':batch}
