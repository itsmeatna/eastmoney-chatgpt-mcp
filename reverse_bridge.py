"""Authenticated outbound-only broker: local PC polls Render over HTTPS; no inbound PC ports."""
import asyncio
import hmac
import json
import os
import secrets
import threading
import time
from collections import deque
from starlette.responses import JSONResponse, Response

class Pending:
    def __init__(self,kind,params):
        self.kind=kind
        self.params=params
        self.event=threading.Event()
        self.result=None
        self.last_delivered=0.0
        self.delivery_attempts=0

class Broker:
    def __init__(self):
        self.cv=threading.Condition()
        self.jobs=deque()
        self.pending={}
        self.last_poll=0.0

    def submit(self,kind,params,timeout=45):
        if kind not in ("quote","kline"):
            raise ValueError("invalid Eastmoney operation")
        job_id=secrets.token_urlsafe(18)
        item=Pending(kind,params)
        with self.cv:
            if len(self.pending)>=24:
                raise RuntimeError("本机行情客户端队列已满")
            self.pending[job_id]=item
            self.jobs.append(job_id)
            print("BROKER_SUBMIT kind=%s code=%s pending=%d" % (kind,str(params.get("secid","?"))[:12],len(self.pending)),flush=True)
            self.cv.notify_all()
        if not item.event.wait(timeout):
            with self.cv:
                self.pending.pop(job_id,None)
            raise RuntimeError("等待本机行情客户端超时；请检查Windows客户端是否保持运行")
        with self.cv:
            self.pending.pop(job_id,None)
        result=item.result
        if not isinstance(result,dict):
            raise RuntimeError("本机行情客户端数据格式错误")
        if not result.get("ok"):
            raise RuntimeError("本机东方财富请求失败："+str(result.get("error","unknown"))[:260])
        payload=result.get("payload")
        if not isinstance(payload,dict) or payload.get("rc")!=0 or not isinstance(payload.get("data"),dict):
            raise RuntimeError("本机未返回有效东方财富行情")
        data=payload["data"]
        data["_source_host"]="local-outbound:"+str(payload.get("source_host","eastmoney"))[:75]
        return data

    def pull(self,timeout=12):
        deadline=time.monotonic()+timeout
        with self.cv:
            self.last_poll=time.monotonic()
            while True:
                while self.jobs:
                    job_id=self.jobs.popleft()
                    item=self.pending.get(job_id)
                    if item is not None and not item.event.is_set():
                        item.last_delivered=time.monotonic()
                        item.delivery_attempts+=1
                        print("BROKER_PULL kind=%s attempt=%d" % (item.kind,item.delivery_attempts),flush=True)
                        return {"id":job_id,"kind":item.kind,"params":item.params}
                # A response can be lost between Render and the PC. Reissue
                # an unacknowledged task with the SAME job ID, at most 5 times.
                now=time.monotonic()
                for job_id,item in self.pending.items():
                    if (not item.event.is_set() and 0<item.delivery_attempts<5
                            and now-item.last_delivered>=6):
                        item.last_delivered=now
                        item.delivery_attempts+=1
                        return {"id":job_id,"kind":item.kind,"params":item.params}
                remain=deadline-time.monotonic()
                if remain<=0:
                    return None
                self.cv.wait(remain)
                self.last_poll=time.monotonic()

    def finish(self,job_id,result):
        with self.cv:
            item=self.pending.get(job_id)
            if item is None or item.event.is_set():
                return False
            item.result=result
            item.event.set()
            return True

    def connected(self):
        with self.cv:
            return time.monotonic()-self.last_poll<=30

broker=Broker()

def token_configured():
    return len(os.getenv("REVERSE_RELAY_TOKEN",""))>=24

def authorized(request):
    key=os.getenv("REVERSE_RELAY_TOKEN","")
    return len(key)>=24 and hmac.compare_digest(request.headers.get("Authorization",""),"Bearer "+key)

def fetch_on_local(host,params):
    kind={"push2.eastmoney.com":"quote","push2his.eastmoney.com":"kline"}.get(host)
    if not kind:
        raise ValueError("unsupported Eastmoney endpoint")
    return broker.submit(kind,params)

async def route_poll(request):
    if not authorized(request):
        return JSONResponse({"error":"unauthorized"},status_code=401)
    # Do NOT keep an HTTP request open for 12 seconds behind Render's edge.
    # Immediate, cache-disabled responses tolerate intermediate proxies better.
    job=broker.pull(0)
    if job is not None:
        print("RELAY_DISPATCH kind=%s code=%s" % (
            job["kind"],str(job["params"].get("secid","?"))[:12]),flush=True)
        return JSONResponse(job,headers={"Cache-Control":"no-store"})
    return Response(status_code=204,headers={"Cache-Control":"no-store"})

async def route_result(request):
    if not authorized(request):
        return JSONResponse({"error":"unauthorized"},status_code=401)
    try:
        if int(request.headers.get("content-length","0"))>2000000:
            return JSONResponse({"error":"result too large"},status_code=413)
        raw=await request.body()
        if len(raw)>2000000:
            return JSONResponse({"error":"result too large"},status_code=413)
        payload=json.loads(raw)
        job_id=payload.get("id")
        result=payload.get("result")
        if not isinstance(job_id,str) or len(job_id)>100 or not isinstance(result,dict):
            raise ValueError("bad response")
    except (ValueError,AttributeError,TypeError):
        return JSONResponse({"error":"invalid data"},status_code=400)
    if not broker.finish(job_id,result):
        return JSONResponse({"error":"expired or unknown job"},status_code=404)
    print("RELAY_RESULT accepted=%s" % bool(result.get("ok")),flush=True)
    return JSONResponse({"accepted":True})
