from http.server import BaseHTTPRequestHandler
import base64, json, os, secrets
from pathlib import Path
from dispatch import (MAX_BYTES, MAX_AI, template, read_xlsx, evaluate, google_map, result_excel, compare)

ROOT=Path(__file__).resolve().parents[1]
class handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def authorized(self):
        token=os.getenv('APP_ACCESS_TOKEN','')
        if not token: return not os.getenv('VERCEL')
        return len(token)>=24 and secrets.compare_digest(self.headers.get('X-App-Token','').encode(),token.encode())
    def write(self,code,data,t='application/json; charset=utf-8',filename=None):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',t)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if filename:self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        p=self.path.split('?')[0]
        if p=='/':
            self.write(200,(ROOT/'public/index.html').read_bytes(),'text/html; charset=utf-8')
        elif p=='/health':
            self.write(200,{'mode':'simulation','real_sends_enabled':False})
        else: self.write(404,{'error':'Not found'})
    def do_POST(self):
        if not self.authorized(): return self.write(401,{'error':'検証版のアクセストークンが必要です。'})
        if self.headers.get('X-Dispatch-Request')!='1' or self.headers.get_content_type()!='application/json':
            return self.write(415,{'error':'形式が異なります。'})
        try:
            n=int(self.headers.get('Content-Length',0))
            if n<0 or n>2_700_000: return self.write(413,{'error':'ファイルが大きすぎます。'})
            body=json.loads(self.rfile.read(n))
            if not isinstance(body,dict): raise ValueError('入力形式が不正です。')
            action=body.get('action')
            if action=='template':
                return self.write(200,template(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','sample.xlsx')
            if action=='compare': return self.write(200,compare())
            if action!='run': return self.write(404,{'error':'Not found'})
            n=body.get('limit',100); ai=body.get('ai',0)
            if type(n) is not int or not 1<=n<=2000 or type(ai) is not int or not 0<=ai<=MAX_AI:
                raise ValueError('件数上限またはAI枠を確認してください。')
            if ai and not (os.getenv('GOOGLE_API_KEY') and os.getenv('GOOGLE_DECISION_MODEL')):
                return self.write(422,{'error':'Googleのキーとモデルを環境変数に設定してください。'})
            data=base64.b64decode(body.get('file',''),validate=True)
            r=evaluate(read_xlsx(data),limit=n,decisions=ai,mapping_fn=google_map if ai else None)
            r['xlsx']=base64.b64encode(result_excel(r)).decode()
            return self.write(200,r)
        except (ValueError,TypeError) as e:
            return self.write(400,{'error':str(e)[:240]})

if __name__=='__main__':
    from http.server import ThreadingHTTPServer
    ThreadingHTTPServer(('127.0.0.1',8080),handler).serve_forever()
