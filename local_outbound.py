"""Windows local Eastmoney agent: PC initiates HTTPS to Render; no Cloudflare tunnel.

Run by double-clicking run_local_relay.cmd. Keep the window open.
Only the single REVERSE_RELAY_TOKEN secret is required in Render Environment.
"""
import importlib.util
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib.parse import urlencode, urlsplit

ROOT=Path(__file__).resolve().parent
STATE=Path(os.getenv("LOCALAPPDATA") or ROOT)/"EastmoneyChatGPT"
RENDER=os.getenv("RENDER_MCP_URL","https://eastmoney-chatgpt-mcp-f7me.onrender.com").rstrip("/")

def log(message):
    print(message,flush=True)

def install_dependencies():
    if importlib.util.find_spec("httpx") is None:
        log("Installing Python dependency httpx ...")
        subprocess.check_call([sys.executable,"-m","pip","install","httpx>=0.27,<1"])

def load_token():
    STATE.mkdir(parents=True,exist_ok=True)
    path=STATE/"relay-token.txt"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(36),encoding="ascii")
    key=path.read_text(encoding="ascii").strip()
    if len(key)<24:
        raise RuntimeError("Invalid relay-token.txt")
    return key

def test_local_eastmoney():
    from cn_relay import query_eastmoney
    log("[1/3] Testing Eastmoney API on this PC...")
    res=query_eastmoney("quote",{"secid":"0.002242","fields":"f43,f57,f58"})
    data=res.get("data",{})
    if str(data.get("f57"))!="002242" or not data.get("f43"):
        raise RuntimeError("Eastmoney test returned unexpected data")
    log("Eastmoney OK: 002242, raw f43="+str(data["f43"]))

def run():
    install_dependencies()
    import httpx
    from cn_relay import query_eastmoney,validate

    url=urlsplit(RENDER)
    if url.scheme!="https" or not url.hostname or not url.hostname.endswith(".onrender.com") or url.username or url.password or url.path not in ("","/") or url.query or url.fragment:
        raise RuntimeError("Invalid Render URL. Must be HTTPS onrender.com host.")
    key=load_token()
    test_local_eastmoney()
    path=STATE/"reverse-env.txt"
    path.write_text("REVERSE_RELAY_TOKEN="+key+"\n",encoding="ascii")
    log("\n[2/3] Add this ONE key to your existing Render service Environment:")
    log("REVERSE_RELAY_TOKEN = "+key)
    log("https://dashboard.render.com/web/srv-dchpcm9ksfps73a1c7r0")
    log("Private key saved to: "+str(path))
    log("Do not share the token in chat, screenshots or GitHub.")
    log("\n[3/3] Connecting to Render over outbound HTTPS...")
    headers={"Authorization":"Bearer "+key,"Accept":"application/json"}
    error_count=0
    ready=False
    with httpx.Client(timeout=httpx.Timeout(15,connect=8),follow_redirects=False,headers=headers) as client:
        while True:
            try:
                res=client.get(RENDER+"/relay/poll")
                if res.status_code==401:
                    if error_count<3 or error_count%12==0:
                        log("Waiting for REVERSE_RELAY_TOKEN in Render Environment. Save and redeploy.")
                    ready=False
                    error_count+=1
                    time.sleep(5)
                    continue
                if res.status_code in (404,405):
                    raise RuntimeError("Render lacks relay routes. Redeploy latest GitHub main.")
                if res.status_code==204:
                    if not ready:
                        log("CONNECTED! Waiting for ChatGPT stock requests. Keep this window open.")
                    error_count=0
                    ready=True
                    time.sleep(2)
                    continue
                res.raise_for_status()
                job=res.json()
                if not isinstance(job,dict):
                    raise ValueError("Invalid broker task")
                job_id=job.get("id")
                kind=job.get("kind")
                params=job.get("params")
                if not isinstance(job_id,str) or len(job_id)>100 or kind not in ("quote","kline") or not isinstance(params,dict):
                    log("Unexpected Render task; rejected.")
                    continue
                log("RECEIVED "+kind+" task for "+str(params.get("secid","?"))[:12])
                try:
                    clean=validate(kind,urlencode(params))
                    result={"ok":True,"payload":query_eastmoney(kind,clean)}
                    log("Completed "+kind+" for "+clean["secid"])
                except Exception as exc:
                    result={"ok":False,"error":str(exc)[:250]}
                    log("Eastmoney error: "+str(exc)[:150])
                delivered=False
                for attempt in range(4):
                    try:
                        sent=client.post(RENDER+"/relay/result",
                            json={"id":job_id,"result":result},timeout=12)
                        if sent.status_code==404:
                            # Retry-safe: already accepted, timed out, or expired.
                            log("Result no longer pending on Render (404).")
                            delivered=True
                            break
                        sent.raise_for_status()
                        log("RESULT SENT to Render ("+kind+").")
                        delivered=True
                        break
                    except (httpx.HTTPError,ValueError) as post_error:
                        log("Result delivery retry "+str(attempt+1)+"/4: "+str(post_error)[:140])
                        time.sleep(1+attempt)
                if not delivered:
                    raise RuntimeError("Failed to deliver task result to Render after four tries")
                error_count=0
                ready=True
            except (httpx.HTTPError,ValueError,RuntimeError) as exc:
                error_count+=1
                if error_count<4 or error_count%12==0:
                    log("Network/relay error (auto-retry): "+str(exc)[:220])
                time.sleep(min(10,2+error_count))

if __name__=="__main__":
    try:
        run()
    except KeyboardInterrupt:
        log("\nWindows local client stopped.")
    except Exception as ex:
        log("\nSTARTUP FAILED: "+str(ex))
        sys.exit(1)
