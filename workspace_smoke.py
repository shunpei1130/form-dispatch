import json, os, uuid
import workspace as w
from dispatch import PURPOSE, read_xlsx, workbook

if not (os.getenv('VERCEL_ENV')=='preview' and os.getenv('VERCEL_GIT_COMMIT_REF')=='workspace-pilot' and os.getenv('VERCEL_GIT_COMMIT_MESSAGE')=='[pilot] Verify isolated workspace database'):
    print('WORKSPACE_SMOKE skip')
    raise SystemExit(0)
if not (os.getenv('FD_DATABASE_URL') and os.getenv('FD_WORKSPACES_JSON')):
    print('WORKSPACE_SMOKE preview_configuration_missing')
    raise SystemExit(1)
tenant='probe_'+uuid.uuid4().hex
try:
    w.init_db()
    w.save_profile(tenant,{'company':'架空','name':'検証','email':'test@example.test','subject':'資料請求','message':'架空データ'})
    for i in (1,56,91):
        w.save_permit(tenant,{'url':f'https://org{i:03}.example.test','org':f'org{i:03}','purpose':PURPOSE,'evidence':'架空試験','expires':'2099-12-31'})
    rows=read_xlsx(workbook(('URL','目的'),[[f'https://org{i:03}.example.test',PURPOSE] for i in (1,56,91)]))
    a=w.create_campaign(tenant,rows)['campaign']
    w.approve(tenant,a)
    r=w.execute(tenant,a,True,limit=10)
    r2=w.execute(tenant,a,False,limit=10)
    zz=w.campaign_result(tenant,a)
    checks={'attempts':r['new_attempts'],'decision':r['decision'],'repeat_attempts':r2['new_attempts'],'confirmed':sum(x['status']=='模擬確認済み' for x in zz['rows']),'unknown':sum(x['status']=='結果不明' for x in zz['rows']),'real_sends':r['real_sends']}
    print('WORKSPACE_SMOKE '+json.dumps(checks))
    assert checks=={'attempts':3,'decision':'ai','repeat_attempts':0,'confirmed':2,'unknown':1,'real_sends':0}
except Exception as e:
    print('WORKSPACE_SMOKE failed '+type(e).__name__)
    raise SystemExit(1)
finally:
    try:
        with w.db(True) as c:
            for table in ('fd_result','fd_attempt','fd_campaign','fd_permits','fd_profile','fd_ai_day','fd_decision_cache','fd_live_day'):
                w.sql(c,'DELETE FROM '+table+' WHERE tenant=?',(tenant,))
    except Exception:
        print('WORKSPACE_SMOKE fixture_cleanup_unverified')
        raise SystemExit(1)
