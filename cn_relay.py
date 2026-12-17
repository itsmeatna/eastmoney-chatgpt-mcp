"""Authenticated fixed-route Eastmoney relay for execution on a China-mainland host.

Not an open proxy: only public quote and K-line endpoints, only six-digit SH/SZ codes.
Never put CN_RELAY_TOKEN in GitHub source control.
"""
import hmac
import json
import os
import re
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import httpx

QUOTE_HOSTS=("push2.eastmoney.com","push2delay.eastmoney.com","1.push2.eastmoney.com")
KLINE_HOSTS=("push2his.eastmoney.com","1.push2his.eastmoney.com")
PATHS={"quote":"/api/qt/stock/get","kline":"/api/qt/stock/kline/get"}
PARAMS={"quote":{"secid","fields","ut"},
        "kline":{"secid","fields1","fields2","klt","fqt","beg","end","lmt","ut"}}
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36",
         "Referer":"https://quote.eastmoney.com/","Accept":"application/json,text/javascript,*/*"}

def validate(kind: str, query: str) -> dict:
    if kind not in PARAMS:
        raise ValueError("unknown operation")
    raw=parse_qs(query,keep_blank_values=True)
    if set(raw)-PARAMS[kind] or any(len(values)!=1 for values in raw.values()):
        raise ValueError("invalid query parameters")
    p={key:values[0] for key,values in raw.items()}
    if not re.fullmatch(r"[01]\.\d{6}",p.get("secid","")):
        raise ValueError("invalid stock code")
    for field in ("fields","fields1","fields2"):
        if field in p and not re.fullmatch(r"f\d{1,3}(,f\d{1,3}){0,24}",p[field]):
            raise ValueError("invalid fields")
    if "ut" in p and not re.fullmatch(r"[0-9a-zA-Z]{1,64}",p["ut"]):
        raise ValueError("invalid ut")
    if kind=="kline":
        if p.get("klt") not in ("101","102","103"):
            raise ValueError("unsupported period")
        if p.get("fqt") not in ("0","1","2"):
            raise ValueError("unsupported adjustment")
        if not p.get("lmt","").isdigit() or not 1<=int(p["lmt"])<=240:
            raise ValueError("invalid limit")
        for field in ("beg","end"):
            if field in p and not re.fullmatch(r"\d{1,8}",p[field]):
                raise ValueError("invalid date")
    return p

def query_eastmoney(kind: str,params: dict) -> dict:
    hosts=QUOTE_HOSTS if kind=="quote" else KLINE_HOSTS
    errors=[]
    with httpx.Client(timeout=httpx.Timeout(7,connect=3),headers=HEADERS,follow_redirects=False,trust_env=False) as client:
        for host in hosts:
            try:
                response=client.get("https://"+host+PATHS[kind],params=params)
                response.raise_for_status()
                payload=response.json()
                if payload.get("rc",0)!=0 or not isinstance(payload.get("data"),dict):
                    raise ValueError("invalid upstream data")
                return {"rc":0,"data":payload["data"],"source_host":host,
                        "fetched_at_utc":datetime.now(timezone.utc).isoformat(timespec="seconds")}
            except (httpx.HTTPError,ValueError) as exc:
                errors.append(host+":"+type(exc).__name__)
                time.sleep(.15)
    raise RuntimeError("all Eastmoney nodes unavailable: "+",".join(errors))

class Handler(BaseHTTPRequestHandler):
    def reply(self,status:int,payload:dict):
        data=json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=="/health":
            self.reply(200,{"status":"ok","upstream":"not_tested"})
            return
        token=os.getenv("CN_RELAY_TOKEN","")
        if len(token)<24 or not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token):
            self.reply(HTTPStatus.UNAUTHORIZED,{"error":"unauthorized"})
            return
        kind={"/v1/quote":"quote","/v1/kline":"kline"}.get(url.path)
        if not kind:
            self.reply(HTTPStatus.NOT_FOUND,{"error":"not_found"})
            return
        try:
            result=query_eastmoney(kind,validate(kind,url.query))
        except ValueError as exc:
            self.reply(HTTPStatus.BAD_REQUEST,{"error":str(exc)})
            return
        except RuntimeError as exc:
            self.reply(HTTPStatus.BAD_GATEWAY,{"error":str(exc)})
            return
        self.reply(HTTPStatus.OK,result)

    def log_message(self,fmt,*args):
        print("http_request",{"method":self.command,"status":args[1] if len(args)>1 else "-"},flush=True)

def main():
    if len(os.getenv("CN_RELAY_TOKEN",""))<24:
        raise RuntimeError("Missing CN_RELAY_TOKEN, use random 24+ chars")
    port=int(os.getenv("PORT","8080"))
    host=os.getenv("BIND_HOST","127.0.0.1")
    if host not in ("127.0.0.1","0.0.0.0"):
        raise RuntimeError("BIND_HOST must be 127.0.0.1 or 0.0.0.0")
    print("Domestic quote relay listening on",host,port,flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=="__main__":
    main()
