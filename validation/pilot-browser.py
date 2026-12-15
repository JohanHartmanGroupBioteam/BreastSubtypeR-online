"""Use only approved examples and a synthetic transport canary against a loopback pilot."""
import argparse
import csv
import io
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright, expect

def check(url, chrome):
    assert url == "http://127.0.0.1:3838"
    marker = b"SYNTHETIC_TASK03_CANARY"
    for method in ("POST", "PUT"):
        try:
            urlopen(Request(url + "/",method=method),timeout=5)
        except HTTPError as exc:
            assert exc.code==403
        else:
            raise AssertionError("Gateway did not deny the write method")
        try:
            urlopen(Request(url + "/", data=marker, method=method), timeout=5)
        except HTTPError as exc:
            assert exc.code == 403 and marker not in exc.read()
        else:
            raise AssertionError("Body-bearing method was accepted")
    print("PASS gateway rejected both synthetic transfers", flush=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome)
        ctx = browser.new_context(accept_downloads=True)
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
        page = ctx.new_page()
        expect.set_options(timeout=60000)
        page.set_default_timeout(60000)
        assert page.goto(url).status == 200
        page.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod")
        expect(page.get_by_text("Remote processing on the host.",exact=False)).to_be_visible()
        expect(page.locator('input[type=file]')).to_have_count(0)
        page.locator("#BSmethod").evaluate("(el)=>el.selectize.setValue('PAM50')")
        page.locator('#pam50_calibration select[id="calibration"]').evaluate("(el)=>el.selectize.setValue('External')")
        external=page.locator('#pam50_calibration select[id="external"]')
        assert external.evaluate("el=>!('Given.mdns' in el.selectize.options) && el.selectize.getValue()===''")
        expect(page.locator('input[type=file]')).to_have_count(0)
        page.locator("#BSmethod").evaluate("(el)=>el.selectize.setValue('sspbc')")
        peer = browser.new_context()
        peer_page = peer.new_page()
        peer_page.goto(url)
        expect(peer_page.locator("#active_source")).to_contain_text("No active dataset")
        old = None
        for key,mode,n in (("oslo","norm",102),("tcga","raw",100)):
            page.locator("#load_example_step1").click()
            page.locator(f'input[name=example_choice][value={key}]').check()
            page.locator("#confirm_example").click()
            radio=page.locator(f'input[name=is_raw_counts][value={mode}]')
            expect(radio).to_be_checked()
            expect(radio).to_be_disabled()
            expect(page.locator("#download")).to_have_count(0)
            if old:
                rejected=ctx.request.get(old)
                assert rejected.status in (404,410,500)
                assert "attachment" not in rejected.headers.get("content-disposition","").lower()
                assert b"PatientID\t" not in rejected.body() and ctx.request.get(url).status==200
                print("STALE_HTTP",rejected.status,"no_attachment_or_table",flush=True)
            page.locator("#map").click()
            expect(page.locator("#input_coverage table")).to_be_visible()
            page.locator("#run").click()
            expect(page.get_by_role("radio",name="Calls only",exact=True)).to_be_checked()
            page.get_by_role("radio",name="Full metrics (incl. ROR)",exact=True).check()
            dl=page.locator("#download")
            expect(dl).to_be_visible()
            with page.expect_download() as wait:
                dl.click()
            export=wait.value
            assert export.suggested_filename == "results-sspbc-5class-full.txt"
            table=csv.reader(io.StringIO("\n".join(l for l in Path(export.path()).read_text().splitlines() if not l.startswith("#"))),delimiter="\t")
            fields=next(table)
            assert len(fields)==32 and "SSP_ROR_Bin" in fields and len(list(table))==n
            page.wait_for_function("['pie1','heat2'].every(id=>document.querySelector('#'+id+' img')?.naturalWidth>0)")
            old=dl.evaluate("el=>el.href")
            expect(page.locator('input[type=file]')).to_have_count(0)
            print(json.dumps(dict(status="PASS",example=key,rows=n,columns=len(fields),plots=2)),flush=True)
        expect(peer_page.locator("#active_source")).to_contain_text("No active dataset")
        expect(peer_page.locator("#download")).to_have_count(0)
        ctx.close()
        expect(peer_page.locator("#active_source")).to_contain_text("No active dataset")
        peer.close()
        print("PASS independent browser remained empty after peer replacement and close",flush=True)
        browser.close()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--chrome",required=True)
    check("http://127.0.0.1:3838",p.parse_args().chrome)
