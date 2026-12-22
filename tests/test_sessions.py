import hashlib,json,os,unittest
from unittest.mock import patch
import sessions
D=hashlib.sha256(b'test-fixture-not-a-real-key').hexdigest()
class Login(unittest.TestCase):
    def test_signature_ttl_and_rotation(self):
        with patch.dict(os.environ,{'FD_WORKSPACES_JSON':json.dumps({'test':D}),'FD_SESSION_SECRET':'X'*48}):
            c=sessions.issue('test',lambda:1000)
            self.assertEqual(sessions.read('fd_workspace='+c,lambda:1001),'test')
            self.assertIsNone(sessions.read('fd_workspace='+c+'.bad',lambda:1001))
            self.assertIsNone(sessions.read('fd_workspace='+c,lambda:1000+sessions.TTL))
            self.assertIsNone(sessions.read('fd_workspace='+c.replace('test','other'),lambda:1001))
            with patch.dict(os.environ,{'FD_WORKSPACES_JSON':json.dumps({'test':'0'*64})}):
                self.assertIsNone(sessions.read('fd_workspace='+c,lambda:1001))
    def test_flags(self):
        h=sessions.header('sample',True)
        for v in ['HttpOnly','SameSite=Strict','Secure','Path=/']:self.assertIn(v,h)
        self.assertIn('Max-Age=0',sessions.header(None,True))
    def test_production_never_sends(self):
        from delivery import live_enabled
        with patch.dict(os.environ,{'VERCEL_ENV':'production','FD_LIVE_ENABLED':'1'}):
            self.assertFalse(live_enabled())
if __name__=='__main__':unittest.main()
