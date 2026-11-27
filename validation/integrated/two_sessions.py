"""Two browser contexts share a constrained server; each must retain its own result."""
import asyncio
import json
from pathlib import Path
import sys
import time
from playwright.async_api import async_playwright, expect

url,root,chrome=sys.argv[1:4]
root=Path(root)
expect.set_options(timeout=60000)
def timed(stage, start):
    print("FOCUS "+json.dumps(dict(stage=stage,start_ms=start,ms=round(time.time()*1000)-start)),flush=True)
def now():return round(time.time()*1000)
async def act(page,locator):
    old=await page.evaluate("window.roundTrips")
    await locator.click()
    await page.wait_for_function("n=>window.roundTrips>n",arg=old)
async def example(p,key):
    await p.locator("#load_example_step1").click()
    await p.locator(f'input[name="example_choice"][value="{key}"]').check()
    await act(p,p.locator("#confirm_example"))
    mode=p.locator('input[name="is_raw_counts"][value="'+('raw' if key=='tcga' else 'norm')+'"]')
    await expect(mode).to_be_checked()
    await expect(mode).to_be_disabled()
async def load(p,key):
    await example(p,key)
    await p.locator("#BSmethod").evaluate("(el)=>el.selectize.setValue('sspbc')")
    await expect(p.locator("#method_help")).to_contain_text("SSPBC")
    await act(p,p.locator("#map"))
    await expect(p.locator("#input_coverage table")).to_be_visible()
    await act(p,p.locator("#run"))
    await expect(p.get_by_role("radio",name="Calls only",exact=True)).to_be_checked()
async def export(p,key,tag):
    d=p.locator("#download")
    await expect(d).to_be_visible()
    async with p.expect_download() as pending:await d.click()
    f=await pending.value
    assert f.suggested_filename=="results-sspbc-5class-full.txt"
    target=root/(tag+".tsv");await f.save_as(target)
    assert target.stat().st_size > 0
    # Both peers are checked against fresh direct API results after the browser exits.
    if tag.startswith("other-"):
        def body(path):return [l for l in path.read_text().splitlines() if not l.startswith("#")]
        assert body(target)==body(root/"concurrent-tcga.tsv")
async def main():
    async with async_playwright() as pw:
        b=await pw.chromium.launch(executable_path=chrome,headless=True)
        a,bctx=await asyncio.gather(b.new_context(accept_downloads=True),b.new_context(accept_downloads=True))
        pa,pb=await asyncio.gather(a.new_page(),bctx.new_page())
        async def init(p):
            p.set_default_timeout(90000)
            await p.goto(url)
            await p.wait_for_function("window.Shiny?.shinyapp?.isConnected() && !!Shiny.shinyapp.$inputValues.BSmethod")
            await p.evaluate("() => {window.roundTrips=0; $(document).on('shiny:idle',()=>window.roundTrips++);}")
        start=now()
        await asyncio.gather(init(pa),init(pb))
        await asyncio.gather(load(pa,"oslo"),load(pb,"tcga"))
        async def full(p,k):
            await act(p,p.get_by_role("radio",name="Full metrics (incl. ROR)",exact=True))
            await export(p,k,"concurrent-"+k)
        start_full=now()
        await asyncio.gather(full(pa,"oslo"),full(pb,"tcga"))
        timed("both sessions first SSP.ROR full downloads",start_full)
        replace=now()
        await example(pa,"tcga")
        await expect(pa.locator("#download")).to_have_count(0)
        timed("confirmed dataset replacement",replace)
        await expect(pb.get_by_role("radio",name="Full metrics (incl. ROR)",exact=True)).to_be_checked()
        await export(pb,"tcga","other-after-replace")
        await a.close()
        await export(pb,"tcga","other-after-close")
        await bctx.close()
        await b.close()
        timed("concurrent independent sessions",start)
asyncio.run(main())
