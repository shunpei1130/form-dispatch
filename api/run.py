from http.server import BaseHTTPRequestHandler
import base64, json, os, secrets, sqlite3
from pathlib import Path
from dispatch import (MAX_BYTES, MAX_AI, CATALOG, PURPOSE, clean_host, template, read_xlsx, evaluate, google_map, result_excel, compare)

import workspace as ws
import sessions

ROOT=Path(__file__).resolve().parents[1]
class handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def authorized(self):
        token=os.getenv('APP_ACCESS_TOKEN','')
        if not token: return not os.getenv('VERCEL')
        return len(token)>=24 and secrets.compare_digest(self.headers.get('X-App-Token','').encode(),token.encode())
    def write(self,code,data,t='application/json; charset=utf-8',filename=None,cookie=None):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',t)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        if cookie is not None:self.send_header('Set-Cookie',cookie)
        if filename:self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        p=self.path.split('?')[0]
        if p=='/':
            self.write(200,(ROOT/'public/index.html').read_bytes(),'text/html; charset=utf-8')
        elif p=='/workspace':
            self.write(200,(ROOT/'public/workspace.html').read_bytes(),'text/html; charset=utf-8')
        elif p in ('/health','/api/run'):
            self.write(200,{'mode':'simulation','real_sends_enabled':False,'fixture_comparison':compare()})
        else: self.write(404,{'error':'Not found'})
    def do_POST(self):
        if self.headers.get('X-Dispatch-Request')!='1' or self.headers.get_content_type()!='application/json':
            return self.write(415,{'error':'形式が異なります。'})
        try:
            n=int(self.headers.get('Content-Length',0))
            if n<0 or n>2_700_000: return self.write(413,{'error':'ファイルが大きすぎます。'})
            body=json.loads(self.rfile.read(n))
            if not isinstance(body,dict): raise ValueError('入力形式が不正です。')
            action=body.get('action')
            hosted=bool(os.getenv('VERCEL'))
            if action=='ws_login':
                invite=body.get('key','')
                tenant=ws.tenant_for(invite)
                signed=sessions.issue(tenant) if tenant else None
                if not signed:return self.write(401,{'error':'ログインできません。ワークスペースキーを確認してください。'})
                return self.write(200,{'signed_in':True},cookie=sessions.header(signed,hosted))
            if action=='ws_logout':return self.write(200,{'signed_in':False},cookie=sessions.header(None,hosted))
            if isinstance(action,str) and action.startswith('ws_'):
                tenant=sessions.read(self.headers.get('Cookie',''))
                if not tenant and not hosted:tenant=ws.tenant_for(self.headers.get('X-App-Token',''))
                if not tenant and os.getenv('VERCEL_ENV')=='preview':tenant=ws.tenant_for(self.headers.get('X-App-Token',''))
                if not tenant:
                    return self.write(401,{'error':'招待済みワークスペースのキーが必要です。'})
                if action=='ws_overview':return self.write(200,ws.overview(tenant))
                if action=='ws_profile':return self.write(200,ws.save_profile(tenant,body))
                if action=='ws_permit':return self.write(200,ws.save_permit(tenant,body))
                if action=='ws_seed':
                    if os.getenv('VERCEL'):return self.write(409,{'error':'ローカル検証のみ使えます。'})
                    return self.write(200,ws.seed(tenant))
                if action=='ws_demo':return self.write(200,ws.create_demo(tenant))
                if action=='ws_create':
                    rows=read_xlsx(base64.b64decode(body.get('file',''),validate=True))
                    return self.write(200,ws.create_campaign(tenant,rows,mode=body.get('mode','simulation')))
                campaign=body.get('campaign','')
                if not isinstance(campaign,str) or len(campaign)!=32:
                    raise ValueError('キャンペーンIDを確認してください。')
                if action=='ws_approve':return self.write(200,ws.approve(tenant,campaign,body.get('confirmation','')))
                if action=='ws_report':return self.write(200,ws.campaign_result(tenant,campaign))
                if action=='ws_run':
                    limit=body.get('limit',10)
                    if type(limit) is not int or not 1<=limit<=25:raise ValueError('1回25件までです。')
                    result=ws.execute(tenant,campaign,body.get('ai') is True,limit=limit)
                    result['xlsx']=base64.b64encode(result_excel(result)).decode()
                    return self.write(200,result)
                return self.write(404,{'error':'Not found'})
            authorized=self.authorized()
            demo_only=bool(os.getenv('VERCEL')) and not os.getenv('APP_ACCESS_TOKEN')
            if not authorized and not demo_only:
                return self.write(401,{'error':'検証版のアクセストークンが必要です。'})
            if action=='template':
                return self.write(200,template(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','sample.xlsx')
            if action=='compare': return self.write(200,compare())
            if action!='run': return self.write(404,{'error':'Not found'})
            n=body.get('limit',100); ai=body.get('ai',0)
            if type(n) is not int or not 1<=n<=2000 or type(ai) is not int or not 0<=ai<=MAX_AI:
                raise ValueError('件数上限またはAI枠を確認してください。')
            if ai and not authorized:
                return self.write(401,{'error':'Google判定には検証版のアクセストークンが必要です。'})
            if ai and not (os.getenv('GOOGLE_API_KEY') and os.getenv('GOOGLE_DECISION_MODEL')):
                return self.write(422,{'error':'Googleのキーとモデルを環境変数に設定してください。'})
            data=base64.b64decode(body.get('file',''),validate=True)
            rows=read_xlsx(data)
            if demo_only and any(clean_host(url) not in CATALOG or purpose!=PURPOSE for _,url,purpose in rows):
                return self.write(422,{'error':'保護付き検証版では架空窓口のサンプルのみ使用できます。'})
            r=evaluate(rows,limit=n,decisions=ai,mapping_fn=google_map if ai else None)
            r['xlsx']=base64.b64encode(result_excel(r)).decode()
            return self.write(200,r)
        except (RuntimeError,sqlite3.DatabaseError):
            return self.write(503,{'error':'永続ストレージが未設定、または処理を確定できませんでした。再送ではなく履歴を確認してください。'})
        except (ValueError,TypeError) as e:
            return self.write(400,{'error':str(e)[:240]})

if __name__=='__main__':
    from http.server import ThreadingHTTPServer
    ThreadingHTTPServer(('127.0.0.1',8080),handler).serve_forever()
