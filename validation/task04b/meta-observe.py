"""Observe one ordinary session and a refused, over-limit file declaration in the local candidate."""
from contract import instance, record, measure, origin, chrome
from playwright.sync_api import sync_playwright
with instance(), sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=chrome)
    ctx=b.new_context(service_workers="block")
    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
    page=ctx.new_page()
    page.goto(origin)
    page.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod")
    assert page.locator('input[type=file]').count()==0
    start=measure()
    outcome=page.evaluate("""()=>new Promise(resolve=>{
       Shiny.shinyapp.makeRequest("uploadInit",[[{name:"fixture.txt",type:"text/plain",size:100}]],
           ()=>resolve("unexpected"),()=>resolve("refused"),[]);
       setTimeout(()=>resolve("timeout"),5000);
    })""")
    after=measure()
    assert outcome=="refused"
    ctx.close();b.close()
    record("websocket-refused-declaration",requests=1,declared_bytes=100,status=outcome,
           before_entries=start[1],after_entries=after[1],body_submitted=False)
