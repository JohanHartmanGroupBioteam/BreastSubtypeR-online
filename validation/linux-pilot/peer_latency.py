"""Measure one peer's UI round trip while the other runs a packaged AUTO analysis."""
import time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
def measure_latency(connect,example,select,chrome,counters):
    tick=lambda:time.time_ns()//1_000_000
    def dialog(p):
        t=tick();p.locator("#load_example_step1").click()
        expect(p.locator("#confirm_example")).to_be_visible(timeout=90000)
        return t,tick()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chrome)
        ca,a=connect(browser);cb,b=connect(browser)
        start,end=dialog(b);idle=end-start
        b.get_by_role("button",name="Cancel",exact=True).click()
        example(a,"tcga");select(a,"#BSmethod","AUTO Mode");a.locator("#map").click()
        expect(a.locator("#input_coverage table")).to_be_visible(timeout=90000)
        before=len(counters.read_text().splitlines());a.locator("#run").click()
        limit=time.monotonic()+20
        while time.monotonic()<limit:
            if any(x.startswith("AUTO_START ") for x in counters.read_text().splitlines()[before:]):break
            time.sleep(.005)
        else:raise TimeoutError("AUTO entry")
        start,end=dialog(b)
        expect(a.locator("#download")).to_be_visible(timeout=90000)
        lines=counters.read_text().splitlines()[before:]
        enter,=[int(x.split()[1]) for x in lines if x.startswith("AUTO_START ")]
        leave,=[int(x.split()[1]) for x in lines if x.startswith("AUTO_END ")]
        ca.close();cb.close();browser.close()
        return dict(idle_ms=idle,peer_ms=end-start,api_ms=leave-enter,submitted_during_api=enter<=start<=leave,
                    response_after_api=end>=leave,auto_iteration_args=[int(x.split()[1]) for x in lines if x.startswith("AUTO_ITER ")])
