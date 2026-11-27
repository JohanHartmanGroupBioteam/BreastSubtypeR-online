from common import *
from proxy_probe import probe
from playwright.sync_api import sync_playwright,expect
import shutil
exports=disk/"exports";exports.mkdir()
measure=disk/"measure";measure.mkdir();measure.chmod(0o777)
results=disk/"sessions";results.mkdir()
chrome=shutil.which("google-chrome")
name="bsr03-science"
errors=[]
def group(key,fn):
    try:fn();record(check=key,status="PASS")
    except Exception as e:
        import traceback
        errors.append(key)
        frames=[f.lineno for f in traceback.extract_tb(e.__traceback__) if Path(f.filename)==Path(__file__)]
        record(check=key,status="FAIL",kind=type(e).__name__,lines=frames)
def clock():return round(time.monotonic()*1000)
def connect(browser):
    ctx=browser.new_context(accept_downloads=True,service_workers="block")
    ctx.route("**/*",lambda rt:rt.continue_() if rt.request.url.startswith(url+"/") else rt.abort())
    page=ctx.new_page();page.set_default_timeout(90000)
    t=clock()
    assert page.goto(url).status==200
    page.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod")
    record(check="browser_connection",ms=clock()-t)
    expect(page.locator('input[type=file]')).to_have_count(0)
    return ctx,page
def setselect(page,selector,value):
    loc=page.locator(selector)
    loc.evaluate("(el,v)=>el.selectize.setValue(v)",value)
    page.wait_for_function("([id,v])=>Shiny.shinyapp.$inputValues[id] === v",arg=[loc.get_attribute("id"),value])
def example(p,key):
    p.locator("#load_example_step1").click()
    p.locator(f'input[name="example_choice"][value="{key}"]').check()
    p.locator("#confirm_example").click()
    radio=p.locator('input[name="is_raw_counts"][value="'+("raw" if key=="tcga" else "norm")+'"]')
    expect(radio).to_be_checked();expect(radio).to_be_disabled()
    expect(p.locator('input[type=file]')).to_have_count(0)
def kind(p,value):
    radio=p.get_by_role("radio",name="Full metrics (incl. ROR)" if value=="full" else "Calls only",exact=True)
    token=radio.get_attribute("value")
    radio.check()
    p.wait_for_function("v=>Shiny.shinyapp.$inputValues.export_kind===v",arg=token)
    expect(radio).to_be_checked()
def download(p,filename,suffix):
    link=p.locator("#download");expect(link).to_be_visible()
    with p.expect_download() as transfer:link.click()
    dl=transfer.value;assert dl.suggested_filename==suffix
    dl.save_as(str(exports/filename))
    return link.evaluate("el=>el.href")
def scientific():
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=chrome)
        ctx,p=connect(b)
        old=None
        for key in ("oslo","tcga"):
            example(p,key)
            if old:
                expect(p.locator("#download")).to_have_count(0)
                assert ctx.request.get(old).status>=400
            p.locator("#map").click()
            expect(p.locator("#input_coverage table")).to_be_visible(timeout=100000)
            for method,code in (("PAM50","pam"),("sspbc","ssp"),("AUTO Mode","auto")):
                setselect(p,"#BSmethod",method)
                if code=="pam":p.locator("#hasClinical").check()
                expect(p.locator("#download")).to_have_count(0)
                p.locator("#run").click()
                expect(p.locator("#download")).to_be_visible(timeout=180000)
                p.wait_for_function("ids=>ids.every(id=>document.querySelector('#'+id+' img')?.naturalWidth>0)",arg=["multi_plot"] if code=="auto" else ["pie1","heat2"])
                if code!="auto":kind(p,"calls")
                elif p.locator('#export_kind input[value=full]').count():raise AssertionError("AUTO full")
                title={"pam":"PAM50","auto":"AUTO","ssp":"sspbc"}[code]
                fname=key.upper()+"-calls.tsv" if code=="pam" else key+"-"+code+".tsv"
                old=download(p,fname,"results-"+title+"-5class-calls.txt")
                if code!="auto":
                    kind(p,"full")
                    fname=key.upper()+"-full.tsv" if code=="pam" else key+"-full.tsv"
                    old=download(p,fname,"results-"+title+"-5class-full.txt")
                if code=="pam":
                    p.locator("#load_example_step1").click()
                    p.get_by_role("button",name="Cancel",exact=True).click()
                    assert ctx.request.get(old).status==200
                record(check="browser_exports_plots",example=key,method=code)
        ctx.close();b.close()
    calls=[s.strip() for s in (measure/"calls").read_text().splitlines()]
    for flag in (0,1):
        for lazy in (0,1):assert f"MAP {flag} 0 {flag} {lazy}" in calls
    record(check="mapping",raw=[False,True],impute=False,length_for_raw=True)
def admission():
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=chrome)
        ctx,p=connect(b)
        example(p,"oslo")
        p.locator("#map").click()
        expect(p.locator("#input_coverage table")).to_be_visible()
        setselect(p,"#BSmethod","cIHC.itr")
        expect(p.locator("#iteration")).to_have_value("100")
        p.locator("#run").click()
        expect(p.locator("#download")).to_be_visible(timeout=180000)
        before=(measure/"calls").read_text().splitlines()
        assert any(l.strip()=="ITER 100" for l in before)
        p.evaluate("Shiny.setInputValue('iteration',101,{priority:'event'})")
        p.wait_for_function("Shiny.shinyapp.$inputValues.iteration===101")
        p.locator("#run").click()
        expect(p.locator("#analysis_error")).to_contain_text("up to 100")
        expect(p.locator("#download")).to_have_count(0)
        assert before==(measure/"calls").read_text().splitlines()
        record(check="iteration",admitted=100,rejected=101,rejected_calls=0)
        ctx.close();b.close()

def oracle(script,args=()):
    bind=mount(dep/"validation","/spec")+mount(harness,"/checks")+mount(exports,"/exports")
    p=docker("run","--rm","--label",label,"--network=none",*limits,*bind,"bsr03:deployment","Rscript","--vanilla",script,*args,timeout=900,ok=False)
    if p.returncode:
        msg=(p.stderr+p.stdout).decode(errors="replace")
        record(check="oracle_diagnostic",script=Path(script).name,
               missing_file="cannot open" in msg,dimension="dim(" in msg,
               mismatch="Mismatch" in msg or "mismatch" in msg,
               check_names="names(" in msg,check_na="is.na" in msg,
               numeric="all.equal" in msg,ordered_calls="as.character" in msg)
        raise RuntimeError("fresh direct comparator")
    for l in p.stdout.decode(errors="replace").splitlines():
        if re.fullmatch(r"(?:PASS (?:OSLO|TCGA)-(?:full|calls)\.tsv \d+ rows \d+ columns|PARITY (?:oslo|tcga) (?:ssp|auto) \d+ \d+\s*|COMPARE candidate (?:raw|norm) full SSP.ROR PASS \d+ \d+\s*)",l):
            print("API",l,flush=True)
def transport():
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=chrome);ctx,p=connect(b)
        docker("exec",name,"sh","-ec",'printf synthetic >/tmp/SYNTHETIC_TASK03_CANARY; touch -a -d @1000000000 /tmp/SYNTHETIC_TASK03_CANARY')
        # Ordinary client negotiation requests a slot with metadata only.
        result=p.evaluate("""()=>new Promise(resolve=>{
          Shiny.shinyapp.makeRequest('uploadInit',[[{name:'synthetic.txt',size:1,type:'text/plain'}]],
            ()=>resolve('accepted'),()=>resolve('denied'),[]);
          setTimeout(()=>resolve('timeout'),5000);
        })""")
        record(check="upload_initialization",outcome=result,status="PASS" if result=="denied" else "FAIL")
        if result!="denied":errors.append("upload_initialization")
        p.evaluate("""()=>{const f={name:['synthetic.txt'],size:[9],type:['text/plain'],datapath:['/tmp/SYNTHETIC_TASK03_CANARY']};
            for(const id of ['GEX','anno','clinic','medians']) Shiny.setInputValue(id,f,{priority:'event'});}""")
        p.locator("#map").click()
        expect(p.locator("#active_source")).to_contain_text("No active dataset")
        example(p,"oslo");setselect(p,"#BSmethod","PAM50")
        setselect(p,'#pam50_calibration select[id$="-calibration"]',"External")
        ext=p.locator('#pam50_calibration select[id$="-external"]')
        choices=ext.evaluate("e=>Object.keys(e.selectize.options).filter(x=>x && x!=='Given.mdns')")
        assert choices and not ext.evaluate("e=>'Given.mdns' in e.selectize.options")
        setselect(p,'#pam50_calibration select[id$="-external"]',choices[0])
        p.locator("#map").click();expect(p.locator("#input_coverage table")).to_be_visible()
        p.locator("#run").click();expect(p.locator("#download")).to_be_visible()
        p.locator("#load_example_step1").click();p.get_by_role("button",name="Cancel",exact=True).click()
        expect(ext).to_have_value(choices[0])
        example(p,"tcga")
        expect(p.locator("#download")).to_have_count(0)
        expect(p.locator('input[type=file]')).to_have_count(0)
        assert out("exec",name,"stat","-c","%X","/tmp/SYNTHETIC_TASK03_CANARY")=="1000000000"
        assert not out("exec",name,"find","/tmp/bsr-hosted","-name","*SYNTHETIC_TASK03_CANARY*")
        logs=docker("logs",name);assert b"SYNTHETIC_TASK03_CANARY" not in logs.stdout+logs.stderr
        record(check="file_events_and_builtin_calibration",unchanged_access_time=True,staged_markers=0)
        # An interrupted WebSocket can restore its session or need a new session.
        p.evaluate("Shiny.shinyapp.$socket.close()")
        try:
            p.wait_for_function("window.Shiny?.shinyapp?.isConnected()",timeout=17000)
            record(check="automatic_reconnect",status="PASS")
        except Exception:
            record(check="automatic_reconnect",status="FAIL")
            errors.append("automatic_reconnect")
            p.reload();p.wait_for_function("window.Shiny?.shinyapp?.isConnected()")
            record(check="fresh_session_after_disconnect",status="PASS")
        ctx.close();b.close()
def sessions():
    py=disk/"venv/bin/python"
    run([py,dep/"validation/integrated/two_sessions.py",url,results,chrome],timeout=600)
    # Reuse all four comparisons including the surviving session's downloads.
    # Bind the directory at its expected location inside the comparator container.
    docker("run","--rm","--label",label,"--network=none",*limits,*mount(results,"/review/validation"),
           *mount(dep/"validation/integrated","/spec"),"bsr03:deployment","Rscript","--vanilla","/spec/session-parity.R",timeout=600)
    record(check="two_peer_sessions",fresh_direct_exports=4)
def observed(phase,extras,checks):
    start(name,extra=extras)
    try:
        t=ready();leaf=resources(name)
        pid=out("inspect","-f","{{.State.Pid}}",name)
        end=disk/("stop-"+phase);samples=disk/(phase+".samples")
        with samples.open("w") as f:
            sampler=sp.Popen(["sudo","-n","python3",str(dep/"validation/synthetic/observe.py"),str(leaf),f"/proc/{pid}/root/tmp",str(end)],stdout=f,stderr=sp.DEVNULL)
            try:
                for k,fn in checks:group(k,fn)
            finally:end.touch();sampler.wait(timeout=20)
        data=[json.loads(l) for l in samples.read_text().splitlines()];last=data[-1]
        record(check="resources",phase=phase,ready_ms=t,peak=last["peak"],cpu_us=last["cpu"]-data[0]["cpu"],temp=max(x["temp"] for x in data),oom=last["events"]["oom"],oom_kill=last["events"]["oom_kill"],swap=max(x["swap"] for x in data))
        assert not last["events"]["oom_kill"]
    finally:stop(name)
wrapper=private/"instrumented-app.R"
wrapper.write_bytes(b'source("/checks/trace.R")\n'+(dep/"app.R").read_bytes())
group("production_gateway",lambda:observed("production",[],[("prefixed_proxy",lambda:probe(name)),("pilot_browser",lambda:run([disk/"venv/bin/python",dep/"validation/pilot-browser.py","--chrome",chrome],timeout=550)),("session_isolation",sessions)]))
group("controlled_rng",lambda:observed("comparison",mount(wrapper,"/srv/breastsubtyper/app.R")+mount(harness,"/checks")+mount(measure,"/measure",True),[("scientific_browser",scientific),("admission_boundary",admission)]))
group("PAM50_direct",lambda:oracle("/spec/parity.R",["/exports"]))
group("AUTO_and_SSP_direct",lambda:oracle("/checks/other-api.R"))
if errors:raise SystemExit(1)
