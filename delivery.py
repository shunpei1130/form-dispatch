"""Explicit, recipient-approved endpoints only; never discover or submit web forms."""
import http.client, ipaddress, json, os, re, socket, ssl
from urllib.parse import urlsplit

def live_enabled():
    return os.getenv('VERCEL_ENV')!='production' and os.getenv('FD_LIVE_ENABLED')=='1'

def route_for(tenant,host,purpose):
    if not live_enabled():return None
    try: conf=json.loads(os.getenv('FD_LIVE_ROUTES_JSON','{}'))
    except ValueError:return None
    target=conf.get(tenant,{}).get(host,{}) if isinstance(conf,dict) else {}
    if not isinstance(target,dict) or target.get('purpose')!=purpose or target.get('automation_consent') is not True:return None
    url=target.get('endpoint')
    if not isinstance(url,str) or len(url)>512:return None
    try:
        p=urlsplit(url)
        if p.scheme!='https' or not p.hostname or p.port not in (443,None) or p.username or p.password or p.query or p.fragment:return None
    except ValueError:return None
    if p.hostname!=host or not re.fullmatch(r'/[a-zA-Z0-9/_-]{1,180}',p.path):return None
    return p

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip):
        super().__init__(host,443,timeout=4,context=ssl.create_default_context());self.ip=ip
    def connect(self):
        self.sock=self._context.wrap_socket(socket.create_connection((self.ip,self.port),timeout=self.timeout),server_hostname=self.host)

def submit(route, body, key):
    """Return a confirmed receipt, otherwise None. One POST; never redirect or retry."""
    conn=None
    try:
        ips={a[4][0] for a in socket.getaddrinfo(route.hostname,443,type=socket.SOCK_STREAM)}
        if not ips or any(not ipaddress.ip_address(i).is_global or ipaddress.ip_address(i).is_multicast or '%' in i for i in ips):
            return None
        conn=PinnedHTTPS(route.hostname,sorted(ips)[0])
        payload=json.dumps(body,ensure_ascii=False).encode()
        conn.request('POST',route.path,body=payload,headers={'Content-Type':'application/json','Idempotency-Key':key,'User-Agent':'FormDispatch/1.0 approved-integration'})
        r=conn.getresponse()
        if r.status not in (200,201,202) or r.getheader('Content-Type','').partition(';')[0].strip().lower()!='application/json':return None
        data=r.read(4097)
        if len(data)>4096:return None
        o=json.loads(data)
        if not isinstance(o,dict) or o.get('accepted') is not True or o.get('idempotency_key')!=key:return None
        receipt=o.get('receipt')
        return receipt if isinstance(receipt,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',receipt) else None
    except (OSError,http.client.HTTPException,ValueError):return None
    finally:
        if conn:conn.close()
