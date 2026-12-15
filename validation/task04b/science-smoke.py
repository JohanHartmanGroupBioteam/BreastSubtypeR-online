"""Two extra examples/methods on the instrumented worker; TSVs stay inside job scratch."""
import sys
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

dest = Path(sys.argv[1])
url = "http://127.0.0.1:3838"
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=sys.argv[2])
    for example, method, regime in (("oslo", "PAM50", "norm"), ("tcga", "AUTO Mode", "raw")):
        context = browser.new_context(accept_downloads=True, service_workers="block")
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url+"/") else route.abort())
        page = context.new_page()
        page.set_default_timeout(90000)
        assert page.goto(url).status == 200
        page.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod")
        page.locator("#load_example_step1").click()
        page.locator(f'input[name=example_choice][value={example}]').check()
        page.locator("#confirm_example").click()
        radio = page.locator(f'input[name=is_raw_counts][value={regime}]')
        expect(radio).to_be_checked()
        expect(radio).to_be_disabled()
        page.locator("#BSmethod").evaluate("(el,v)=>el.selectize.setValue(v)", method)
        page.wait_for_function("v=>Shiny.shinyapp.$inputValues.BSmethod===v", arg=method)
        if example == "oslo":
            page.locator("#hasClinical").check()
        page.locator("#map").click()
        expect(page.locator("#input_coverage table")).to_be_visible(timeout=100000)
        page.locator("#run").click()
        expect(page.locator("#download")).to_be_visible(timeout=180000)
        kinds = ("calls","full") if example=="oslo" else ("calls",)
        for kind in kinds:
            if kind == "full":
                page.get_by_role("radio", name="Full metrics (incl. ROR)",exact=True).check()
                page.wait_for_function("Shiny.shinyapp.$inputValues.export_kind==='full'")
            filename = f"OSLO-{kind}.tsv" if example=="oslo" else "tcga-auto.tsv"
            with page.expect_download() as pending:
                page.locator("#download").click()
            dl = pending.value
            assert dl.suggested_filename.endswith("-"+kind+".txt")
            dl.save_as(str(dest/filename))
        context.close()
    browser.close()
