"""Eastmoney unofficial read-only quote MCP. This is a web API, not exchange-grade market data."""
import os, re, time, statistics
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import httpx
import reverse_bridge
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse
from starlette.requests import Request

SH=ZoneInfo("Asia/Shanghai")
QUOTE_FIELDS="f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f86,f168,f169,f170"
K_FIELDS="f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36",
         "Referer":"https://quote.eastmoney.com/","Accept":"application/json,text/javascript,*/*"}
app=FastMCP("Eastmoney A-share Market Data",
            instructions="只读非官方公开行情。进行实时分析必须核对snapshot_time_shanghai和close_status。未核验收盘不得声称已获收盘数据。",
            host="0.0.0.0",port=int(os.getenv("PORT","8000")),stateless_http=True,json_response=True)

@app.custom_route("/health",methods=["GET"])
async def health(_: Request):
    return JSONResponse({"status":"ok","feed":"not_checked",
        "local_outbound_enabled":reverse_bridge.token_configured(),
        "local_pc_connected":reverse_bridge.broker.connected(),
        "service":"Eastmoney A-share Market Data"})

@app.custom_route("/relay/poll",methods=["GET"])
async def relay_poll(request: Request):
    return await reverse_bridge.route_poll(request)

@app.custom_route("/relay/result",methods=["POST"])
async def relay_result(request: Request):
    return await reverse_bridge.route_result(request)

def market(code: str):
    v=str(code).strip().upper()
    if re.fullmatch(r"[01]\.\d{6}",v):
        return v,v[2:]
    m=re.fullmatch(r"(SH|SZ)?(\d{6})",v)
    if not m: raise ValueError("只支持沪深六位股票/ETF代码")
    prefix,n=m.groups()
    if prefix=="SH": flag="1"
    elif prefix=="SZ": flag="0"
    elif n[0] in "569": flag="1"
    elif n[0] in "0123": flag="0"
    else: raise ValueError("未知市场代码")
    return flag+"."+n,n

def fetch(host,path,params):
    """Try a small, bounded set of Eastmoney mirrors. Never substitute another provider."""
    if host == "push2.eastmoney.com":
        hosts = ("push2.eastmoney.com", "push2delay.eastmoney.com",
                 "1.push2.eastmoney.com", "7.push2.eastmoney.com")
    elif host == "push2his.eastmoney.com":
        hosts = ("push2his.eastmoney.com", "1.push2his.eastmoney.com",
                 "7.push2his.eastmoney.com")
    else:
        raise ValueError("未允许的行情域名")
    params = {**params, "ut": "bd1d9ddb04089700cf9c27f6f7426281"}
    if reverse_bridge.token_configured():
        return reverse_bridge.fetch_on_local(host,params)
    cn_url = os.getenv("CN_RELAY_BASE_URL", "").strip().rstrip("/")
    if cn_url:
        from urllib.parse import urlsplit
        u = urlsplit(cn_url)
        if u.scheme != "https" or not u.netloc or u.username or u.password or u.query or u.fragment:
            raise RuntimeError("CN_RELAY_BASE_URL 必须是纯 HTTPS 服务根地址")
        token = os.getenv("CN_RELAY_TOKEN", "")
        if len(token) < 24:
            raise RuntimeError("CN_RELAY_TOKEN 未设置或长度不足24字符")
        route = {"push2.eastmoney.com": "/v1/quote",
                 "push2his.eastmoney.com": "/v1/kline"}.get(host)
        if not route:
            raise ValueError("代理仅允许报价与K线")
        try:
            with httpx.Client(timeout=httpx.Timeout(15, connect=5), follow_redirects=False) as client:
                response = client.get(cn_url + route, params=params,
                    headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
                response.raise_for_status()
                payload = response.json()
            if payload.get("rc") != 0 or not isinstance(payload.get("data"), dict):
                raise ValueError("国内代理未返回有效行情")
            result = payload["data"]
            result["_source_host"] = "cn-relay:" + str(payload.get("source_host", "eastmoney"))
            return result
        except (httpx.HTTPError, ValueError, TypeError) as ex:
            raise RuntimeError("中国大陆行情代理请求失败：" + str(ex)[:190]) from ex
    issues = []
    with httpx.Client(timeout=httpx.Timeout(8,connect=4),follow_redirects=False,headers=HEADERS) as client:
        for target in hosts:
            try:
                r = client.get("https://" + target + path, params=params)
                r.raise_for_status()
                obj = r.json()
                if obj.get("rc", 0) != 0 or not isinstance(obj.get("data"), dict):
                    raise ValueError("返回非成功或data格式异常")
                result = obj["data"]
                result["_source_host"] = target
                return result
            except (httpx.HTTPError, ValueError, TypeError) as ex:
                issues.append(target + ": " + str(ex)[:85])
                time.sleep(.15)
    raise RuntimeError("东方财富各节点均不可用：" + "; ".join(issues)[:450])

def number(v):
    if v in (None,"-",""): return None
    return float(v)

def scaled(v,dp):
    a=number(v)
    return round(a/10**dp,dp) if a is not None else None

def stamp(v):
    if v in (None,0,"-"): return None
    s=str(v)
    try:
        if len(s)==12 and s.startswith("20"):
            dt=datetime.strptime(s,"%Y%m%d%H%M").replace(tzinfo=SH)
        elif len(s)==14 and s.startswith("20"):
            dt=datetime.strptime(s,"%Y%m%d%H%M%S").replace(tzinfo=SH)
        elif len(s) in (10,13) and s.isdigit():
            dt=datetime.fromtimestamp(int(s)/(1000 if len(s)==13 else 1),tz=SH)
        else: return None
        return dt.isoformat(timespec="seconds")
    except (ValueError,OSError,OverflowError): return None

def quote(code):
    sec,n=market(code)
    d=fetch("push2.eastmoney.com","/api/qt/stock/get",
            {"secid":sec,"fields":QUOTE_FIELDS})
    if str(d.get("f57"))!=n: raise ValueError("接口返回股票代码不匹配")
    dp=int(d["f59"]) if str(d.get("f59","")).isdigit() else (3 if n.startswith(("588","589","51","56","15","16","18")) else 2)
    if dp not in range(6): raise ValueError("价格精度异常")
    p=scaled(d.get("f43"),dp)
    if p is None or p<=0: raise ValueError("无有效股票报价")
    return {"code":n,"name":d.get("f58"),"secid":sec,"price_yuan":p,
            "open_yuan":scaled(d.get("f46"),dp),"high_yuan":scaled(d.get("f44"),dp),
            "low_yuan":scaled(d.get("f45"),dp),"previous_close_yuan":scaled(d.get("f60"),dp),
            "change_pct":scaled(d.get("f170"),2),"turnover_pct":scaled(d.get("f168"),2),
            "amount_yuan":number(d.get("f48")),"volume_raw":number(d.get("f47")),
            "snapshot_time_shanghai":stamp(d.get("f86")),
            "fetched_at_shanghai":datetime.now(SH).isoformat(timespec="seconds"),
            "source":"东方财富非官方网页接口","source_host":d.get("_source_host"),"warning":"报价快照并不等于已核实的收盘数据"}

def bars(code,limit=100,period="daily",adjust="forward"):
    sec,n=market(code)
    if period not in ("daily","weekly","monthly"): raise ValueError("period使用daily/weekly/monthly")
    if adjust not in ("none","forward","backward"): raise ValueError("adjust使用none/forward/backward")
    if not isinstance(limit,int) or limit<1 or limit>240: raise ValueError("limit范围1–240")
    d=fetch("push2his.eastmoney.com","/api/qt/stock/kline/get",
        {"secid":sec,"fields1":"f1,f2,f3,f4,f5,f6","fields2":K_FIELDS,
         "klt":{"daily":101,"weekly":102,"monthly":103}[period],
         "fqt":{"none":0,"forward":1,"backward":2}[adjust],"beg":"0","end":"20500101","lmt":limit})
    out=[]
    for row in d.get("klines") or []:
        x=row.split(",")
        if len(x)<11: raise ValueError("日K字段异常")
        out.append({"date":x[0],"open":float(x[1]),"close":float(x[2]),
                    "high":float(x[3]),"low":float(x[4]),
                    "volume_raw":float(x[5]),"amount_yuan":float(x[6]),
                    "change_pct":float(x[8]),"turnover_pct":float(x[10])})
    if not out: raise ValueError("无有效K线")
    return out

def ma(values,n):
    return round(statistics.mean(values[-n:]),4) if len(values)>=n else None

def ema(values,n):
    a=2/(n+1)
    t=values[0]
    result=[]
    for v in values:
        t=a*v+(1-a)*t
        result.append(t)
    return result

def rsi(values,n=14):
    if len(values)<n+1:return None
    gains=[];losses=[]
    for i in range(1,len(values)):
        d=values[i]-values[i-1]
        gains.append(max(d,0));losses.append(max(-d,0))
    up=statistics.mean(gains[:n]);down=statistics.mean(losses[:n])
    for g,l in zip(gains[n:],losses[n:]):
        up=(up*(n-1)+g)/n;down=(down*(n-1)+l)/n
    return round(100 if down==0 and up>0 else (50 if down==0 else 100-100/(1+up/down)),2)

@app.tool()
def get_quote(code:str)->dict:
    """即时读取东方财富公开报价。示例 002242, 688347, 588170, 600519。"""
    return quote(code)

@app.tool()
def get_kline(code:str,limit:int=60,period:str="daily",adjust:str="forward")->dict:
    """读取1至240根股票或ETF历史K线，支持前复权、后复权和不复权。"""
    b=bars(code,limit,period,adjust)
    return {"code":market(code)[1],"period":period,"adjust":adjust,"bars":b,"bar_count":len(b)}

@app.tool()
def get_market_analysis(code:str)->dict:
    """首选技术分析工具。最新快照、MA、RSI、MACD和未复权K线收盘核验。"""
    q=quote(code)
    k=bars(code,180,"daily","forward")
    raw=bars(code,2,"daily","none")
    closes=[x["close"] for x in k]
    ts=q["snapshot_time_shanghai"]
    aligned=bool(ts and ts[:10]==raw[-1]["date"] and
                  abs(q["price_yuan"]-raw[-1]["close"])<=max(.011,q["price_yuan"]*.00005))
    close_verified=bool(aligned and ts[11:16]>="15:00" and ts[11:16]<="23:59")
    close_status="close_verified" if close_verified else ("intraday" if aligned else "unverified")
    ef=ema(closes,12);es=ema(closes,26)
    dif=[a-b for a,b in zip(ef,es)]
    dea=ema(dif,9)
    return {"quote":q,"close_verification":{
                "close_status":close_status,"latest_daily_date":raw[-1]["date"],
                "latest_unadjusted_daily_close":raw[-1]["close"],
                "data_is_from_today":bool(ts and ts[:10]==datetime.now(SH).date().isoformat()),
                "note":"仅行情时间>=15:00且报价与未复权日线一致才认为最近交易日收盘核验成功"},
            "technical":{"ma5":ma(closes,5),"ma10":ma(closes,10),
                "ma20":ma(closes,20),"ma60":ma(closes,60),
                "rsi14":rsi(closes),"macd_dif":round(dif[-1],4),
                "macd_dea":round(dea[-1],4),"macd_histogram":round((dif[-1]-dea[-1])*2,4)},
            "history_adjustment":"forward","latest_5_bars":k[-5:]}

@app.tool()
def compare_quotes(codes:list[str])->dict:
    """同时查询1–12只沪深股票和ETF。"""
    if not 1<=len(codes)<=12:raise ValueError("最多12只")
    out=[]
    for code in codes:
        try:out.append(quote(code))
        except Exception as ex:out.append({"requested_code":code,"error":str(ex)})
    return {"quotes":out}

@app.tool()
def get_watchlist()->dict:
    """读取环境变量 WATCHLIST_CODES 中的常用证券。"""
    codes=list(dict.fromkeys(x.strip() for x in os.getenv("WATCHLIST_CODES","002242,688347,588170").split(",") if x.strip()))
    return {"codes":codes,"count":len(codes),"note":"任意有效沪深代码可以直接get_quote/get_market_analysis查询，无需修改关注列表"}

@app.tool()
def get_watchlist_quotes()->dict:
    """读取配置的关注列表报价。"""
    return compare_quotes(get_watchlist()["codes"][:12])

if __name__=="__main__":
    # One bounded startup probe allows cloud egress diagnosis without exposing a public debug endpoint.
    import threading
    def _probe_upstream():
        try:
            q=quote("002242")
            print("EASTMONEY_UPSTREAM_PROBE success code=002242 source_host=" + str(q.get("source_host")) +
                  " snapshot_time=" + str(q.get("snapshot_time_shanghai")),flush=True)
        except Exception as ex:
            print("EASTMONEY_UPSTREAM_PROBE failed " + str(ex)[:500],flush=True)
    threading.Thread(target=_probe_upstream,daemon=True).start()
    app.run(transport="streamable-http")
