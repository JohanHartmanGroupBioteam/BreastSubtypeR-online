"""Focused testing on a private Linux runner. Emit aggregates only; scratch is ephemeral."""
from pathlib import Path
import csv
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time

image=sys.argv[1]
observers=Path(sys.argv[2]).resolve()
python=sys.argv[3]
here=Path(__file__).resolve().parent
chrome=shutil.which("google-chrome") or shutil.which("chromium")
assert chrome
url="http://127.0.0.1:3838"
case=Path(tempfile.mkdtemp(dir=os.environ["BSR_PRIVATE"],prefix="focus-"))
case.chmod(0o755)
results=case/"validation"
results.mkdir()
limits=["--cpus=2","--memory=4000000000","--memory-swap=4000000000"]
active=set()
def emit(**d):print("FOCUS",json.dumps(d,separators=(",",":")),flush=True)
def call(cmd,label,timeout=900):
    p=sp.run(cmd,capture_output=True,text=True,timeout=timeout)
    if p.returncode:
        # Diagnostics are structural only. Raw observer output stays private.
        lines=(p.stderr+"\n"+p.stdout).splitlines()
        classes=[l.split(":",1)[0].strip() for l in lines if l.startswith(("AssertionError","TimeoutError","Error","RuntimeError","PermissionError","FileNotFoundError","playwright."))]
        frames=[(Path(file).name,number) for file,number in re.findall(r'File "([^"]+)", line (\d+)',p.stderr) if Path(file).name in ("browser.py","calibration-browser.py","two_sessions.py")]
        landmarks={}
        for fn in results.glob("*/browser-results.json"):
            rows=json.loads(fn.read_text())
            if rows:
                landmarks[fn.parent.name]={k:v for k,v in rows[-1].items() if k in ("classes","kind","cohort","step","case","rerun_default","status")}
        r_errors=[s[:120] for s in lines if s.startswith(("Error: ","Execution halted")) and not any(c in s for c in ("/","@","<","http"))]
        emit(failed=label,status=p.returncode,exception=[x[:90] for x in classes[-3:]],locations=frames[-4:],last_completed=landmarks,r_errors=r_errors[-2:])
        raise RuntimeError(label)
    return p.stdout.strip()
def mount(src,dest,w=False):
    return ["--mount",f"type=bind,src={src},dst={dest}"+("" if w else ",readonly")]
def offline(script,args,label):
    name="bsr-candidate-aux-"+label
    active.add(name)
    return call(["docker","run","--name",name,"--rm","--pull=never","--network=none",*limits,
        "--user",f"{os.getuid()}:{os.getgid()}","-e","HOME=/tmp","-e","R_LIBS_USER=/opt/bsr/library",
        *mount(case,"/review",True),*mount(observers,"/obs"),image,"Rscript","--vanilla","/obs/"+script,*args],label)
def remove(name):
    # Only remove containers created by this test on this ephemeral runner.
    if name in active:
        sp.run(["docker","rm","-f",name],capture_output=True,timeout=20)
        active.remove(name)
def start(label,extra=(),command=()):
    name="bsr-candidate-"+label;active.add(name)
    call(["docker","run","--name",name,"-d","--pull=never",*limits,"-p","127.0.0.1:3838:3838",*extra,image,*command],label)
    start_time=time.monotonic()
    until=start_time+120
    while time.monotonic()<until:
        p=sp.run(["curl","-fsS","--max-time","6",url],capture_output=True)
        if p.returncode==0 and b"iBreastSubtypeR" in p.stdout:break
        time.sleep(.4)
    else:raise TimeoutError(label+" startup")
    gate=case/(label+"-limits.json")
    call(["python3",str(here.parent/"cgroups.py"),name,str(gate)],label+"-limits")
    info=json.loads(gate.read_text())
    leaf=next(h["levels"][0]["path"] for h in info["hierarchy"] if h["version"]=="cgroup2")
    emit(startup=label,http=200,ms=round((time.monotonic()-start_time)*1000),cpu=info["gate"]["min_cpu_quota_equivalent"],memory=info["gate"]["min_memory_bytes"])
    return name,leaf
def driver(script,args,label):
    return call([python,str(script),*map(str,args)],label)
def counters():
    return (results/"counters"/"counters").read_text().splitlines()
def stats(data,start,end):
    subset=[r for r in data if start<=r["ms"]<=end]
    a=min(data,key=lambda r:abs(r["ms"]-start));b=min(data,key=lambda r:abs(r["ms"]-end))
    return dict(cpu_us=b["cpu"]-a["cpu"],sampled_ram=max(x["ram"] for x in [a,b,*subset]),
                sampled_tmp=max(x["temp"] for x in [a,b,*subset]),peak=b["peak"])
def focused():
    name,leaf=start("launcher",command=["Rscript","--vanilla","-e",
        'options(shiny.host="0.0.0.0",shiny.port=3838L,shiny.launch.browser=FALSE,sass.cache=file.path(tempdir(),"sass")); BreastSubtypeR::iBreastSubtypeR()'])
    cmd='''from playwright.sync_api import sync_playwright
import sys
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=sys.argv[1]); page=b.new_page(); page.goto("http://127.0.0.1:3838"); page.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod"); b.close()
'''
    call([python,"-c",cmd,chrome],"documented-launcher-browser")
    emit(check="documented iBreastSubtypeR() launcher browser",status="PASS")
    remove(name)
    counter_dir=results/"counters";counter_dir.mkdir();counter_dir.chmod(0o777)
    wrapper=case/"app.R"
    wrapper.write_text('source("/bsr-counters.R")\n'+(here.parents[1]/"app.R").read_text())
    target,leaf=start("focused",extra=mount(counter_dir,"/measure",True)+mount(here/"counters.R","/bsr-counters.R")+mount(wrapper,"/srv/breastsubtyper/app.R"))
    call(["docker","cp",target+":/opt/bsr/library/BreastSubtypeR/RshinyTest",str(case/"examples")],"public-examples")
    offline("make-coverage-inputs.R",["/review/work/coverage"],"fixtures")
    offline("reference-inputs.R",[],"references")
    driver(observers/"browser.py",[url,case/"examples",case/"work/coverage",results/"browser","--chromium",chrome],"SSP-example-coverage-recovery")
    rows=json.loads((results/"browser/browser-results.json").read_text())
    assert rows[-1]["status"]=="PASS"
    for e in rows:
        if 'stale_download_http' in e or 'stale_full_download_http' in e:
            emit(stale_http=e.get("stale_download_http",e.get("stale_full_download_http")),case=e.get("cohort",e.get("replacement")))
        if 'case' in e:emit(coverage_case=e["case"],notice_or_recovery=bool(e.get("notice") or e.get("recovered") or e["case"]=="corrected"))
    offline("parity.R",["/review/examples","/review/work/coverage","/review/validation/browser"],"direct-ssp")
    with (results/"browser/api-parity.tsv").open() as f:rows=list(csv.DictReader(f,delimiter="\t"))
    emit(SSP_direct_exports=len(rows),cells=sum(int(r["cells"]) for r in rows),mismatches=sum(int(r["total_mismatches"]) for r in rows))
    driver(observers/"calibration-browser.py",[url,results/"calibration","--chromium",chrome],"PAM50-calibration-and-late-SSP")
    rows=json.loads((results/"calibration/browser-results.json").read_text())
    for e in rows:
        if "calls_and_full" in e:emit(pam=e["step"],cohort=e["cohort"],result=e["calls_and_full"])
        elif "cross_feature" in e:emit(**e)
    observed=[s.strip() for s in counters()]
    assert "MAP 1 0 0" in observed and "MAP 0 0 0" in observed and "MAP 1 0 1" in observed and "MAP 0 0 1" in observed
    emit(actual_API_counts={k:observed.count(k) for k in sorted(set(observed))})
    remove(target)

def simultaneous():
    # Fresh, uninstrumented container; both users share the same server cgroup.
    target,leaf=start("concurrent")
    pid=call(["docker","inspect","-f","{{.State.Pid}}",target],"pid")
    stop=case/"stop";samples=case/"samples"
    with samples.open("w") as out:
        sampler=sp.Popen(["sudo","-n","python3",str(here.parent/"synthetic/observe.py"),leaf,f"/proc/{pid}/root/tmp",str(stop)],stdout=out)
    try:
        events=driver(here/"two_sessions.py",[url,results,chrome],"concurrent-independence")
    finally:
        stop.touch()
        assert sampler.wait(timeout=15)==0
        data=[json.loads(l) for l in samples.read_text().splitlines()]
        assert data;end=data[-1];emit(concurrent_peak=end["peak"],cpu_us=end["cpu"]-data[0]["cpu"],temp_max=max(x["temp"] for x in data),events=end["events"])
        assert end["events"]["oom"]==end["events"]["oom_kill"]==0
    for l in events.splitlines():
        if l.startswith("FOCUS "):
            e=json.loads(l[6:]);emit(**e,**stats(data,e["start_ms"],e["start_ms"]+e["ms"]))
    remove(target)
    comparison=call(["docker","run","--rm","--pull=never","--network=none","--name","bsr-candidate-session-parity",*limits,
        "--user",f"{os.getuid()}:{os.getgid()}","-e","HOME=/tmp",
        *mount(case,"/review"),*mount(here,"/spec"),image,"Rscript","--vanilla","/spec/session-parity.R"],"two-session-direct")
    outcomes=[l.split() for l in comparison.splitlines() if l.startswith("COMPARE candidate")]
    assert len(outcomes)==4 and all(row[4:6]==["SSP.ROR","PASS"] for row in outcomes)
    for row in outcomes:emit(session_export=row[3],direct="PASS",rows=int(row[6]),columns=int(row[7]))
    emit(check="two simultaneous independent contexts and retained peer result after replacement and close",status="PASS")
if __name__=="__main__":
    try:
        if os.getenv("CANDIDATE_PHASE")!="sessions":focused()
        simultaneous()
    finally:
        for n in list(active):remove(n)
        shutil.rmtree(case)
