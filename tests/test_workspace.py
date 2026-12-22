import base64, concurrent.futures, hashlib, io, json, os, tempfile, threading, unittest, urllib.request, urllib.error
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from workspace import *
from dispatch import workbook, HEADERS
from api.run import handler
P={'company':'架空商事','name':'試験太郎','email':'sample@example.test','subject':'資料希望','message':'これは架空の内容です。'}
def fixture(n, start=1,purpose=PURPOSE):
    return [(j+2,f'https://org{i:03}.example.test',purpose) for j,i in enumerate(range(start,start+n))]
class Work(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'FD_SQLITE':self.d.name+'/test.sqlite3','FD_DATABASE_URL':'','FD_WORKSPACES_JSON':'','VERCEL':'','GOOGLE_DECISION_MODEL':'gemini-3.1-flash-lite'})
        self.env.start()
        self.addCleanup(self.env.stop);self.addCleanup(self.d.cleanup)
        save_profile('alpha',P)
    def permit(self,i,expires='2099-01-01',t='alpha',enabled=True):
        save_permit(t,{'url':f'https://org{i:03}.example.test','org':f'org{i:03}','purpose':PURPOSE,'evidence':'契約テスト','expires':expires,'enabled':enabled})
    def campaign(self,rows,t='alpha'):
        i=create_campaign(t,rows)['campaign'];approve(t,i);return i
    def test_permission_and_confirmation(self):
        self.permit(1);i=create_campaign('alpha',fixture(2))['campaign']
        with self.assertRaises(ValueError):execute('alpha',i)
        approve('alpha',i)
        r=execute('alpha',i);self.assertEqual(r['new_attempts'],1)
        self.assertEqual([x['status'] for x in r['rows']],['模擬確認済み','保留'])
        self.assertEqual(campaign_result('alpha',i)['rows'][1]['status'],'保留')
        self.assertEqual(execute('alpha',i)['new_attempts'],0)
    def test_concurrent_once_and_restart(self):
        self.permit(1);ids=[self.campaign(fixture(1)) for i in range(8)]
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            counts=list(pool.map(lambda i:execute('alpha',i)['new_attempts'],ids))
        self.assertEqual(sum(counts),1)
        restarted=self.campaign(fixture(1));self.assertEqual(execute('alpha',restarted)['new_attempts'],0)
    def test_no_retry_indeterminate(self):
        self.permit(91);i=self.campaign(fixture(1,91));r=execute('alpha',i)
        self.assertEqual(r['rows'][0]['status'],'結果不明');self.assertEqual(execute('alpha',i)['new_attempts'],0)
        j=self.campaign(fixture(1,91));self.assertEqual(execute('alpha',j)['new_attempts'],0)
    def test_tenant_isolation(self):
        save_profile('beta',{**P,'message':'Bだけ'})
        self.permit(1);self.permit(1,t='beta')
        a=self.campaign(fixture(1),'alpha');b=self.campaign(fixture(1),'beta')
        with self.assertRaises(ValueError):campaign_result('beta',a)
        with self.assertRaises(ValueError):approve('beta',a)
        self.assertEqual(execute('alpha',a)['new_attempts'],1);self.assertEqual(execute('beta',b)['new_attempts'],1)
        self.assertEqual(len(overview('beta')['campaigns']),1)
    def test_profile_snapshot(self):
        a=create_campaign('alpha',fixture(1))['campaign']
        save_profile('alpha',{**P,'message':'次回だけ'})
        self.assertEqual(pending_campaign('alpha',a)[0]['message'],P['message'])
    def test_expiry_and_revocation(self):
        self.permit(1,'2020-01-01'); self.permit(2,enabled=False)
        i=self.campaign(fixture(2));r=execute('alpha',i)
        self.assertEqual(r['new_attempts'],0);self.assertTrue(all(x['status']=='保留' for x in r['rows']))
    def test_invalid_real_company_never_visited(self):
        save_permit('alpha',{'url':'https://real-company.invalid','org':'real-company','purpose':PURPOSE,'evidence':'架空記述','expires':'2099-01-01'})
        i=self.campaign([(2,'https://real-company.invalid',PURPOSE)])
        self.assertEqual(execute('alpha',i)['rows'][0]['status'],'対象外')
    def test_model_scope_and_cache(self):
        calls=[]
        for i in (56,57):self.permit(i)
        a=self.campaign(fixture(1,56));b=self.campaign(fixture(1,57))
        def mapper(labels):calls.append(labels);return LABELS
        self.assertEqual(execute('alpha',a,True,mapper)['decision'],'ai')
        self.assertEqual(execute('alpha',b,False,mapper)['decision'],'cache')
        self.assertEqual(calls,[list(LABELS)])
    def test_invalid_model_fails_closed(self):
        self.permit(56);a=self.campaign(fixture(1,56))
        r=execute('alpha',a,True,lambda _:dict(LABELS,extra='email'))
        self.assertEqual(r['new_attempts'],0);self.assertEqual(r['rows'][0]['status'],'要確認')
    def test_hard_daily_quota(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            x=list(pool.map(lambda _:reserve_decision('alpha',3),range(24)))
        self.assertEqual(sum(x),3);self.assertTrue(reserve_decision('beta',3))
    def test_auth_environments(self):
        token='Z'*40
        with patch.dict(os.environ,{'VERCEL':'1','FD_WORKSPACES_JSON':json.dumps({'alpha':hashlib.sha256(token.encode()).hexdigest()})}):
            self.assertEqual(tenant_for(token),'alpha');self.assertIsNone(tenant_for('Y'*40))
        with patch.dict(os.environ,{'VERCEL':'1','FD_WORKSPACES_JSON':''}):
            self.assertIsNone(tenant_for(''))
            with self.assertRaises(RuntimeError):overview('alpha')
    def test_demo_preserves_profile(self):
        a=create_demo('alpha')['campaign']; self.assertEqual(len(campaign_result('alpha',a)['rows']),3)
        self.assertFalse(campaign_result('alpha',a)['approved'])
        b=create_campaign('alpha',fixture(1))['campaign']
        self.assertEqual(pending_campaign('alpha',b)[0]['message'],P['message'])
    def test_http_end_to_end(self):
        with ThreadingHTTPServer(('127.0.0.1',0),handler) as s:
            t=threading.Thread(target=s.serve_forever,daemon=True);t.start();self.addCleanup(t.join)
            u=f'http://127.0.0.1:{s.server_port}'
            def call(action,**more):
                data=json.dumps({'action':'ws_'+action,**more}).encode()
                req=urllib.request.Request(u+'/api/run',data=data,headers={'Content-Type':'application/json','X-Dispatch-Request':'1'})
                with urllib.request.urlopen(req) as f:return json.load(f)
            try:
                self.assertIn(b'Form Dispatch',urllib.request.urlopen(u+'/workspace').read())
                call('profile',**P)
                call('permit',url='https://org001.example.test',org='org001',purpose=PURPOSE,evidence='検証',expires='2099-12-31')
                b=workbook(HEADERS,[['https://org001.example.test',PURPOSE]])
                i=call('create',file=base64.b64encode(b).decode())['campaign']
                with self.assertRaises(urllib.error.HTTPError):call('run',campaign=i)
                call('approve',campaign=i)
                x=call('run',campaign=i);self.assertTrue(x['xlsx']);self.assertEqual(x['new_attempts'],1)
                self.assertEqual(call('report',campaign=i)['rows'][0]['status'],'模擬確認済み')
                self.assertEqual(call('run',campaign=i)['new_attempts'],0)
            finally:s.shutdown()
if __name__=='__main__':unittest.main()
