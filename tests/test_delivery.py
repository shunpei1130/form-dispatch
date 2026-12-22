import json, os, socket, tempfile, unittest
from unittest.mock import patch,MagicMock
from urllib.parse import urlsplit
import delivery
import workspace as w

HOST='receiving-partner.invalid'
ROUTES={'alpha':{HOST:{'purpose':'資料請求','automation_consent':True,'endpoint':'https://'+HOST+'/consented/intake'}}}
class Delivery(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        p=patch.dict(os.environ,{'VERCEL':'','FD_DATABASE_URL':'','FD_SQLITE':self.d.name+'/test.sqlite3','FD_LIVE_ENABLED':'1','FD_LIVE_ROUTES_JSON':json.dumps(ROUTES)})
        p.start();self.addCleanup(p.stop)
    def test_configuration_gates(self):
        self.assertIsNotNone(delivery.route_for('alpha',HOST,'資料請求'))
        self.assertIsNone(delivery.route_for('beta',HOST,'資料請求'))
        self.assertIsNone(delivery.route_for('alpha',HOST,'営業'))
        with patch.dict(os.environ,{'FD_LIVE_ENABLED':'0'}):
            self.assertIsNone(delivery.route_for('alpha',HOST,'資料請求'))
            with self.assertRaises(ValueError):w.create_campaign('alpha',[(2,'https://'+HOST,'資料請求')],mode='live')
    def test_private_addresses_rejected_before_connect(self):
        dest=delivery.route_for('alpha',HOST,'資料請求')
        for ip in ['127.0.0.1','10.0.0.1','169.254.169.254','::1','224.0.0.1']:
            with patch('delivery.socket.getaddrinfo',return_value=[(None,None,None,None,(ip,443))]),patch('delivery.PinnedHTTPS') as c:
                self.assertIsNone(delivery.submit(dest,{},'key'));c.assert_not_called()
    def test_receipt_and_redirect(self):
        route=delivery.route_for('alpha',HOST,'資料請求')
        with patch('delivery.socket.getaddrinfo',return_value=[(None,None,None,None,('93.184.216.34',443))]),patch('delivery.PinnedHTTPS') as c:
            resp=c.return_value.getresponse.return_value
            resp.status=201;resp.getheader.return_value='application/json';resp.read.return_value=b'{"accepted":true,"idempotency_key":"k","receipt":"ref"}'
            self.assertEqual(delivery.submit(route,{},'k'),'ref')
            self.assertIsNone(delivery.submit(route,{},'wrong'))
            resp.status=302
            self.assertIsNone(delivery.submit(route,{},'k'))
            self.assertEqual(c.return_value.request.call_count,3)
    def test_live_campaign_requires_consent_and_does_not_retry(self):
        w.save_profile('alpha',{'company':'架空','name':'テスト','email':'team@example.test','subject':'資料','message':'サンプル'})
        rows=[(2,'https://'+HOST,'資料請求')]
        a=w.create_campaign('alpha',rows,mode='live')['campaign']
        with self.assertRaises(ValueError):w.approve('alpha',a)
        w.approve('alpha',a,'実送信を承認')
        with patch('workspace.submit',return_value=None) as mock:
            self.assertEqual(w.execute('alpha',a)['new_attempts'],0);mock.assert_not_called()
            w.save_permit('alpha',{'url':'https://'+HOST,'org':'partner','purpose':'資料請求','evidence':'テスト許可','expires':'2099-12-31'})
            r=w.execute('alpha',a);self.assertEqual(r['new_attempts'],1);self.assertEqual(r['real_sends'],0)
            self.assertEqual(r['rows'][0]['status'],'結果不明')
            b=w.create_campaign('alpha',rows,mode='live')['campaign'];w.approve('alpha',b,'実送信を承認')
            self.assertEqual(w.execute('alpha',b)['new_attempts'],0);mock.assert_called_once()
            payload=mock.call_args.args[1];self.assertEqual(payload['message'],'サンプル')
if __name__=='__main__':unittest.main()
