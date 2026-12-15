"""Protocol checks on a loopback gateway with a synthetic, byte-counting upstream."""
import argparse, contextlib, http.client, os, subprocess, tempfile, threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from runpy import run_path

marker=b"SYNTHETIC_TASK03_CANARY"
class Upstream(BaseHTTPRequestHandler):
    def reply(self):
        if self.headers.get("Transfer-Encoding","").lower()=="chunked":
            count=0
            while True:
                n=int(self.rfile.readline(64).split(b";")[0],16)
                if n==0:
                    self.rfile.readline(64)
                    break
                if n>128:raise ValueError("Fixture exceeds observer bound")
                count+=len(self.rfile.read(n))
                self.rfile.readline(2)
        else:
            n=int(self.headers.get("Content-Length",0))
            if n>128:raise ValueError("Fixture exceeds observer bound")
            count=len(self.rfile.read(n))
        self.server.events.append((self.command,count))
        self.send_response(200);self.send_header("Content-Length","0");self.end_headers()
    do_GET=do_HEAD=do_POST=do_PUT=do_PATCH=do_DELETE=do_OPTIONS=do_TRACE=reply
    def log_message(self,*args):pass

def request(method,path="/",body=None,chunk=False):
    with contextlib.closing(http.client.HTTPConnection("127.0.0.1",3838,timeout=4)) as client:
        client.request(method,path,body=[body] if chunk else body,encode_chunked=chunk)
        res=client.getresponse()
        assert marker not in res.read()
        return res.status

@contextlib.contextmanager
def gateway(exe,config,tmp):
    with tempfile.TemporaryFile() as logs:
        proc=subprocess.Popen([exe,"run","--config",str(config),"--adapter","caddyfile"],
             stdout=logs,stderr=logs,env=dict(os.environ,BSR_BIND="127.0.0.1",XDG_CONFIG_HOME=tmp,XDG_DATA_HOME=tmp))
        try:
            for _ in range(80):
                if proc.poll() is not None:raise RuntimeError("Gateway startup failed")
                try:
                    if request("GET")==200:break
                except OSError:pass
                time.sleep(.1)
            else:raise TimeoutError("Gateway readiness deadline")
            yield
        finally:
            proc.terminate();proc.wait(timeout=10)
        logs.seek(0);assert marker not in logs.read()

def guard(events):
    if any(n for method,n in events):
        raise AssertionError("Unexpected bytes reached the synthetic upstream")

def main(exe):
    root=Path(__file__).resolve().parents[1]
    wait=run_path(str(root/"validation/wait-ready.py"))["wait_ready"]
    with ThreadingHTTPServer(("127.0.0.1",3839),Upstream) as upstream,tempfile.TemporaryDirectory() as tmp:
        upstream.events=[]
        thread=threading.Thread(target=upstream.serve_forever,daemon=True);thread.start()
        try:
            try:wait("http://127.0.0.1:3838/",.35)
            except TimeoutError:pass
            else:raise AssertionError("An unavailable gateway passed readiness")
            try:wait("http://127.0.0.1:3839/",.35)
            except TimeoutError:pass
            else:raise AssertionError("A 200 response without the app passed readiness")
            control=Path(tmp)/"control.Caddyfile"
            control.write_text("{\n admin off\n auto_https off\n}\nhttp://127.0.0.1:3838 {\n reverse_proxy 127.0.0.1:3839\n}\n")
            with gateway(exe,control,tmp):
                upstream.events.clear()
                assert request("POST",body=marker)==200
                assert upstream.events==[("POST",len(marker))]
                try:guard(upstream.events)
                except AssertionError:pass
                else:raise AssertionError("Observer missed deliberately forwarded bytes")
            with gateway(exe,root/"hosted/Caddyfile",tmp):
                cases=[]
                for method in ("GET","HEAD"):
                    cases.extend([(method,"/",None,False),(method,"/",marker,False),(method,"/",marker,True)])
                cases.extend((m,"/",marker,False) for m in ("POST","PUT","PATCH","DELETE","OPTIONS","TRACE","UNKNOWN"))
                cases.extend((m,p,None,False) for p in ("/session/synthetic/upload/1","/uploadie/","/session/synthetic/upload/") for m in ("GET","HEAD","POST"))
                for method,path,body,chunk in cases:
                    upstream.events.clear()
                    status=request(method,path,body,chunk)
                    if method in ("GET","HEAD") and path=="/":
                        if body is None:assert status==200
                        else:assert status in (200,403,413)
                        assert upstream.events==([(method,0)] if status==200 else [])
                    else:assert status==403 and not upstream.events
                    guard(upstream.events)
                    print("CASE",method,"root" if path=="/" else "upload","chunked" if chunk else "fixed",
                          len(body or b""),status,sum(n for _,n in upstream.events))
        finally:upstream.shutdown();thread.join()
    print("PASS readiness and forwarding negative controls; tested requests delivered zero body bytes to the upstream")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--caddy",required=True);main(p.parse_args().caddy)
