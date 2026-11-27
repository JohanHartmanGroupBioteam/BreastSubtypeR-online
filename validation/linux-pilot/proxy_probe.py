"""Exercise the gateway behind a separate path-stripping loopback proxy."""
from common import *
from playwright.sync_api import sync_playwright,expect
import signal,shutil
def probe(name):
    exe=disk/"routing-caddy";docker("cp",name+":/usr/local/bin/caddy",exe)
    cfg=disk/"routing.Caddyfile"
    cfg.write_text("""{
    admin off
    auto_https off
    persist_config off
    log {
        output discard
    }
}
http://127.0.0.1:3840 {
    handle_path /pilot/* {
        reverse_proxy 127.0.0.1:3838 {
            header_up X-Forwarded-Prefix /pilot
            header_up X-Forwarded-Proto https
        }
    }
}
""")
    target="http://127.0.0.1:3840/pilot/"
    def launch():
        return sp.Popen([exe,"run","--config",cfg,"--adapter","caddyfile"],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    proc=launch()
    try:
        for _ in range(60):
            try:
                with urlopen(target,timeout=2) as res:assert res.status==200
                break
            except OSError:time.sleep(.2)
        else:raise TimeoutError("proxy readiness")
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path=shutil.which("google-chrome"))
            ctx=b.new_context(accept_downloads=True,service_workers="block")
            ctx.route("**/*",lambda rt:rt.continue_() if rt.request.url.startswith(target) else rt.abort())
            p=ctx.new_page();ws=[]
            p.on("websocket",lambda event:ws.append(event.url.startswith("ws://127.0.0.1:3840/pilot/")))
            p.goto(target)
            p.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod",timeout=25000)
            p.locator("#load_example_step1").click()
            p.locator('input[name=example_choice][value=oslo]').check();p.locator("#confirm_example").click()
            p.locator("#BSmethod").evaluate("el=>el.selectize.setValue('sspbc')")
            p.locator("#map").click();expect(p.locator("#input_coverage table")).to_be_visible(timeout=60000)
            p.locator("#run").click()
            with p.expect_download(timeout=90000) as event:p.locator("#download").click(timeout=90000)
            assert event.value.suggested_filename=="results-sspbc-5class-calls.txt" and any(ws)
            record(check="prefix_stripped_proxy",root=200,websocket=True,download=True)
            proc.kill();proc.wait(timeout=5)
            p.wait_for_function("!Shiny.shinyapp.isConnected()",timeout=10000)
            proc=launch()
            try:
                p.wait_for_function("Shiny.shinyapp.isConnected()",timeout=18000)
                record(check="proxy_interruption",automatic=True,retained_download=p.locator("#download").count()==1)
            except Exception:
                record(check="proxy_interruption",automatic=False)
                p.reload()
                p.wait_for_function("window.Shiny?.shinyapp?.isConnected()",timeout=25000)
                record(check="fresh_routed_session",status="PASS")
            ctx.close();b.close()
    finally:
        if proc.poll() is None:proc.terminate();proc.wait(timeout=10)
