from common import *
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import shutil
failures=[]
def test(key,fn):
    try:
        fn();record(check=key,status="PASS")
    except Exception as e:
        failures.append(key);record(check=key,status="FAIL",reason=type(e).__name__)
    finally:
        stop("bsr03-life")
name="bsr03-life"
def profile(value):
    args=[] if value is None else ["-e","BSR_HOSTED_PROFILE="+value]
    r=docker("run","--rm","--label",label,"--network=none",*limits,*args,"bsr03:deployment",ok=False)
    assert r.returncode==64 and b"Hosted profile unavailable." in r.stderr
for value in (None,"research-uploads"):test("refused_profile_"+str(value),lambda v=value:profile(v))
def inject(variant,kind):
    start(name,variant);t=ready()
    pid=out("exec",name,"sh","-ec",('pgrep -P 1 -x R' if kind=="worker" else 'pgrep -P 1 -x caddy'))
    assert pid.isdigit()
    docker("exec",name,"kill","-KILL",pid)
    rc=int(docker("wait",name,timeout=15).stdout)
    logs=docker("logs",name)
    message=logs.stdout+logs.stderr
    label_text=b"R worker" if kind=="worker" else b"gateway"
    if variant=="frozen":
        assert rc==1 and b"Hosted process ended." in message
    else:
        assert rc==137 and b"Hosted "+label_text+b" stopped unexpectedly (status 137)." in message
    assert not json.loads(out("inspect",name))[0]["State"]["Running"]
    record(check="child_exit",revision=variant,child=kind,exit=rc,ready_ms=t)
for variant in ("deployment",):
    for kind in ("worker","gateway"):test(variant+"_"+kind,lambda v=variant,k=kind:inject(v,k))
def storage():
    cmd=["bash","-ec",'mkdir -m 700 /tmp/bsr-hosted /tmp/bsr-hosted/worker; touch /tmp/bsr-hosted/worker/obsolete /tmp/unrelated-test-sentinel; exec bash /opt/bsr/hosted/start.sh']
    start(name,cmd=cmd);t=ready()
    docker("exec",name,"sh","-ec",'test -e /tmp/unrelated-test-sentinel && test ! -e /tmp/bsr-hosted/worker/obsolete && test "$(stat -c %a /tmp/bsr-hosted/worker)" = 700')
    meta=json.loads(out("inspect",name))[0]
    assert meta["HostConfig"]["ReadonlyRootfs"] and not any(m["Type"]=="volume" for m in meta["Mounts"])
    ports=out("exec",name,"cat","/proc/net/tcp")
    assert "00000000:0EFE" in ports and "0100007F:0EFF" in ports and "00000000:0EFF" not in ports
    assert list(meta["HostConfig"]["PortBindings"])==["3838/tcp"]
    fs=out("exec",name,"stat","-f","-c","%S %b","/tmp").split()
    assert int(fs[0])*int(fs[1])==128*1024**2
    r=docker("exec",name,"sh","-c","dd if=/dev/zero of=/tmp/bsr-hosted/worker/fill bs=1048576 count=129",ok=False)
    assert r.returncode!=0 and b"No space left" in r.stderr
    r=docker("exec",name,"sh","-c","printf x >/tmp/full-check",ok=False)
    assert r.returncode!=0
    docker("exec",name,"rm","/tmp/bsr-hosted/worker/fill")
    assert ready()<85000
    docker("stop","-t","10",name)
    meta=json.loads(out("inspect",name))[0]
    assert meta["State"]["ExitCode"]==143 and not meta["State"]["OOMKilled"]
    docker("start",name);restart=ready()
    record(check="storage_restart",actual_bytes=int(fs[0])*int(fs[1]),enospc=True,ready_ms=t,restart_ms=restart,external=3838,loopback=3839)
test("scratch_stale_stop_restart",storage)
def mock():
    temp=disk/"canary-caddy"
    docker("create","--name",name,"--label",label,"bsr03:deployment")
    docker("cp",name+":/usr/local/bin/caddy",temp)
    run(["python3",dep/"validation/gateway-canary.py","--caddy",temp])
    temp.unlink()
test("zero_forwarded_canary_mock_upstream",mock)
def http():
    start(name);ready()
    marker=b"SYNTHETIC_TASK03_CANARY"
    for method,path in (("POST","/"),("PUT","/"),("PATCH","/"),("DELETE","/"),("POST","/session/synthetic/upload/1"),("GET","/session/synthetic/upload/1"),("HEAD","/uploadie/")):
        try:urlopen(Request(url+path,data=marker if method not in ("GET","HEAD") else None,method=method),timeout=5)
        except HTTPError as exc:assert exc.code==403 and marker not in exc.read()
        else:raise AssertionError("write route accepted")
    logs=docker("logs",name); assert marker not in logs.stdout+logs.stderr
    with urlopen(Request(url,headers={"X-Forwarded-Proto":"https","X-Forwarded-Prefix":"/pilot"})) as res:assert res.status==200
    try:
        with urlopen(url+"/pilot/") as res:code=res.status
    except HTTPError as exc:code=exc.code
    record(check="unstripped_path",http=code)
test("ordinary_http_policy",http)
def cleanup_in_place():
    # A test-only parent inspects the same tmpfs after the real supervisor exits.
    wrapper='bash /opt/bsr/hosted/start.sh & p=$!; trap "kill -TERM $p" USR1; while kill -0 "$p" 2>/dev/null; do wait "$p" || true; done; test -e /tmp/peer-owned && test ! -e /tmp/bsr-hosted/worker'
    start(name,cmd=["bash","-c",wrapper]);ready()
    docker("exec",name,"sh","-ec","touch /tmp/peer-owned /tmp/bsr-hosted/worker/owned")
    docker("kill","--signal=USR1",name)
    assert int(docker("wait",name,timeout=20).stdout)==0
test("cleanup_on_same_scratch",cleanup_in_place)
def full_start():
    cmd=["bash","-c","dd if=/dev/zero of=/tmp/fill bs=1M count=129 2>/dev/null || true; exec bash /opt/bsr/hosted/start.sh"]
    start(name,cmd=cmd)
    rc=int(docker("wait",name,timeout=25).stdout)
    logs=docker("logs",name)
    data=logs.stdout+logs.stderr
    record(check="startup_at_scratch_limit",exit=rc,diagnoses_storage=(b"No space left" in data or b"ENOSPC" in data))
    assert rc!=0 and b"SYNTHETIC_TASK03_CANARY" not in data
test("scratch_exhausted_start",full_start)
if failures:raise SystemExit(1)
