"""Launch-only non-destructive bootstrap for the dedicated production store."""
import json,os
import sessions
from workspace import db, init_db, sql, live_enabled
if not (os.getenv('VERCEL_ENV')=='production' and os.getenv('VERCEL_GIT_COMMIT_REF')=='main' and os.getenv('VERCEL_GIT_COMMIT_MESSAGE')=='[release] Initialize dedicated Form Dispatch production database'):
    print('PROD_SMOKE skipped')
    raise SystemExit(0)
try:
    assert not live_enabled()
    assert os.getenv('FD_DATABASE_URL')
    orig=os.environ['FD_DATABASE_URL']
    alt=os.getenv('FD_DATABASE_URL_UNPOOLED') or orig
    os.environ['FD_DATABASE_URL']=alt
    init_db()
    os.environ['FD_DATABASE_URL']=orig
    with db() as c:
        keys=('fd_profile','fd_permits','fd_campaign','fd_attempt','fd_result','fd_ai_day','fd_decision_cache','fd_live_day')
        found=sql(c,"SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN (?,?,?,?,?,?,?,?)",keys).fetchone()[0]
        assert found==len(keys)
    ticket=sessions.issue('owner')
    assert ticket and sessions.read(sessions.NAME+'='+ticket)=='owner'
    assert sessions.read('') is None
    print('PROD_SMOKE '+json.dumps({'migration_tables':found,'workspace_session':True,'anonymous_rejected':True,'live_delivery':False}))
except Exception as e:
    print('PROD_SMOKE fail '+type(e).__name__)
    raise SystemExit(1)
