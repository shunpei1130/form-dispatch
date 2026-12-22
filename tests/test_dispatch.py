import base64, io, json, os, threading, unittest, urllib.request, urllib.error
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from openpyxl import load_workbook,Workbook
from dispatch import *
from api.run import handler

class Core(unittest.TestCase):
    def test_fixture(self):
        self.assertEqual(len(read_xlsx(template())),100)
    def test_compare(self):
        k=compare()
        self.assertEqual([k[m]['counts']['模擬確認済み'] for m in ('rules','mixed','all')],[55,80,5])
        self.assertEqual([k[m]['ai_calls'] for m in ('rules','mixed','all')],[0,1,5])
        self.assertEqual(k['mixed']['counts']['結果不明'],10)
        self.assertEqual(k['all']['counts']['未処理'],85)
    def test_models(self):
        for invalid in [{}, {'お問い合わせ概要':'subject','ご相談の詳細':'email'},dict(LABELS,unexpected='email'),None]:
            called=[]
            def f(labels): called.append(labels);return invalid
            r=evaluate(read_xlsx(template()),decisions=5,mapping_fn=f)
            self.assertEqual(r['counts']['模擬確認済み'],55)
            self.assertEqual(r['counts']['要確認'],25)
            self.assertEqual(called,[list(LABELS)])
    def test_ai_off(self):
        with patch.dict(os.environ,{'GOOGLE_API_KEY':'','GOOGLE_DECISION_MODEL':''}):
            self.assertIsNone(google_map(list(LABELS)))
    def test_bound_and_order(self):
        r=evaluate([(2,'https://org056.example.test',PURPOSE),(3,'https://org001.example.test',PURPOSE),(4,'https://alias.example.test',PURPOSE)],1,1,lambda _:LABELS)
        self.assertEqual([x['status'] for x in r['rows']],['未処理','模擬確認済み','重複'])
        self.assertEqual(r['ai_calls'],0)
    def test_only_permission(self):
        rows=[(2,'https://org001.example.test','求人'),(3,'https://real-company.invalid',PURPOSE),(4,'https://org085.example.test',PURPOSE)]
        r=evaluate(rows,decisions=1,mapping_fn=lambda _:self.fail())
        self.assertEqual(r['attempts'],0);self.assertEqual(r['counts']['対象外'],3)
    def test_url(self):
        for x in ('http://org001.example.test','https://org001.example.test@localhost','https://org001.example.test:123','https://org001.example.test\\@example.test','https://org001.example.test\n'):
            self.assertIsNone(clean_host(x))
    def test_unknown(self):
        r=evaluate([(2,'https://org091.example.test',PURPOSE),(3,'https://org091.example.test',PURPOSE)])
        self.assertEqual(r['attempts'],1);self.assertEqual(r['counts']['結果不明'],1);self.assertEqual(r['counts']['模擬確認済み'],0)
    def test_export_no_formula(self):
        r=evaluate([(2,'=1+1',PURPOSE)])
        w=load_workbook(io.BytesIO(result_excel(r)))
        self.assertEqual(w.active['B2'].data_type,'s')
        self.assertEqual(w.active['B2'].value,'=1+1')
    def test_formula_input_rejected(self):
        w=Workbook();w.active.append(HEADERS);w.active.append(['=1+1',PURPOSE]);b=io.BytesIO();w.save(b)
        with self.assertRaises(ValueError):read_xlsx(b.getvalue())
    def test_bad_workbook(self):
        for b in (b'',b'123',workbook(('会社',),[['例']]),workbook(HEADERS,[])):
            with self.assertRaises(ValueError):read_xlsx(b)
    def test_no_model_leak(self):
        got=[]
        def f(labels):got.extend(labels);return LABELS
        r=evaluate([(2,'https://org058.example.test?x=privateData',PURPOSE)],decisions=1,mapping_fn=f)
        self.assertEqual(got,list(LABELS));self.assertEqual(r['counts']['模擬確認済み'],1)
    def test_rows_limit(self):
        with self.assertRaises(ValueError):read_xlsx(workbook(HEADERS,[['https://a.example.test',PURPOSE]]*(MAX_ROWS+1)))
    def test_mock_receipt(self):
        r=evaluate([(i,f'https://org{i:03}.example.test',PURPOSE) for i in range(1,56)])
        ref=[x['receipt'] for x in r['rows']]
        self.assertEqual(len(set(ref)),55);self.assertTrue(all(x.startswith('TEST-') for x in ref))

class HTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s=ThreadingHTTPServer(('127.0.0.1',0),handler)
        cls.t=threading.Thread(target=cls.s.serve_forever,daemon=True);cls.t.start()
        cls.u=f'http://127.0.0.1:{cls.s.server_port}'
    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown();cls.s.server_close();cls.t.join()
    def call(self,d,token='',headers=True):
        h={'X-App-Token':token}
        if headers:h.update({'X-Dispatch-Request':'1','Content-Type':'application/json'})
        req=urllib.request.Request(self.u+'/api/run',data=json.dumps(d).encode(),headers=h)
        try:
            with urllib.request.urlopen(req) as f:return f.status,f.read()
        except urllib.error.HTTPError as e:return e.code,e.read()
    def test_ui(self):
        with urllib.request.urlopen(self.u) as f:
            self.assertIn(b'Form Dispatch',f.read())
        with urllib.request.urlopen(self.u+'/api/run') as f:
            probe=json.load(f);self.assertFalse(probe['real_sends_enabled']);self.assertEqual(probe['fixture_comparison']['mixed']['ai_calls'],1)
    def test_deployed_fail_closed(self):
        with patch.dict(os.environ,{'VERCEL':'1','APP_ACCESS_TOKEN':''}):
            self.assertEqual(self.call({'action':'template'})[0],200)
            self.assertEqual(self.call({'action':'run','ai':1})[0],401)
            external=workbook(HEADERS,[['https://real-company.invalid',PURPOSE]])
            self.assertEqual(self.call({'action':'run','file':base64.b64encode(external).decode()})[0],422)
            self.assertEqual(self.call({'action':'run','file':base64.b64encode(template()).decode()})[0],200)
    def test_auth_and_csrf(self):
        with patch.dict(os.environ,{'APP_ACCESS_TOKEN':'Z'*25}):
            self.assertEqual(self.call({'action':'template'})[0],401)
            self.assertEqual(self.call({'action':'template'},'Z'*25,False)[0],415)
            self.assertEqual(self.call({'action':'template'},'Z'*25)[0],200)
    def test_end_to_end(self):
        with patch.dict(os.environ,{'VERCEL':'','APP_ACCESS_TOKEN':''}):
            st,b=self.call({'action':'template'});self.assertEqual(st,200)
            st,b=self.call({'action':'run','limit':100,'ai':0,'file':base64.b64encode(b).decode()});self.assertEqual(st,200)
            o=json.loads(b);self.assertEqual(o['counts']['模擬確認済み'],55)
            self.assertEqual(o['real_sends'],0)
            self.assertEqual(load_workbook(io.BytesIO(base64.b64decode(o['xlsx'])),read_only=True).active.max_row,101)
    def test_ai_not_configured(self):
        with patch.dict(os.environ,{'VERCEL':'','APP_ACCESS_TOKEN':'','GOOGLE_API_KEY':'','GOOGLE_DECISION_MODEL':''}):
            self.assertEqual(self.call({'action':'run','ai':1,'file':''})[0],422)
    def test_validation(self):
        with patch.dict(os.environ,{'VERCEL':'','APP_ACCESS_TOKEN':''}):
            for obj in ([],{'action':'run','limit':True},{'action':'run','ai':6},{'action':'run','file':'!!'}):
                self.assertEqual(self.call(obj)[0],400)
if __name__=='__main__':unittest.main()
