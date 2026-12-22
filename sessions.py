"""Signed, host-only invite session. Never persist the invite in the browser."""
import base64, hashlib, hmac, json, os, re, secrets, time
from http.cookies import SimpleCookie

NAME='fd_workspace'
TTL=12*60*60
def _settings():
    key=os.getenv('FD_SESSION_SECRET','')
    if len(key)<32: return None,{}
    try: members=json.loads(os.getenv('FD_WORKSPACES_JSON','{}'))
    except ValueError: return None,{}
    return (key.encode(),members) if isinstance(members,dict) else (None,{})
def _digest(tenant,m):
    d=m.get(tenant,'')
    return d if isinstance(d,str) and re.fullmatch(r'[a-f0-9]{64}',d) else None
def _signature(body,key,digest):
    return hmac.new(key,body.encode()+b'.'+digest.encode(),hashlib.sha256).hexdigest()
def issue(tenant,clock=time.time):
    key,m=_settings()
    d=_digest(tenant,m)
    if not key or not d:return None
    body=tenant+'.'+str(int(clock())+TTL)+'.'+secrets.token_hex(16)
    return body+'.'+_signature(body,key,d)
def read(cookie,clock=time.time):
    if not isinstance(cookie,str) or len(cookie)>2000:return None
    key,m=_settings()
    if not key:return None
    jar=SimpleCookie()
    try:
        jar.load(cookie); t=jar[NAME].value
        tenant,until,nonce,sig=t.split('.')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',tenant) or not re.fullmatch(r'[0-9a-f]{32}',nonce) or not re.fullmatch(r'[0-9a-f]{64}',sig) or not re.fullmatch(r'\d{1,11}',until):return None
        now=int(clock())
        if not now<int(until)<=now+TTL:return None
        d=_digest(tenant,m)
        if d and hmac.compare_digest(sig,_signature('.'.join((tenant,until,nonce)),key,d)):return tenant
    except (KeyError,ValueError,TypeError):return None
    return None
def header(value,secure):
    return f'{NAME}={value or ""}; Path=/; Max-Age={TTL if value else 0}; HttpOnly; SameSite=Strict'+('; Secure' if secure else '')
