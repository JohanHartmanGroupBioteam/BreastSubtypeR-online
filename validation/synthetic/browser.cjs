const { chromium } = require("playwright-core");
const { performance } = require("node:perf_hooks");
const fs = require("node:fs");
const path = require("node:path");

const [mode, regime, limitText, work] = process.argv.slice(2);
const limit = Number(limitText);
const fixture = regime + "_5350x100";
const fixtureDir = path.join(work, "fixtures", fixture);
const url = "http://127.0.0.1:3838/";
function record(data) {
    console.log("MEASURE " + JSON.stringify({mode, regime, ...data}));
}
async function stage(name, fn) {
    const start = performance.now();
    const epoch = Date.now();
    const value = await fn();
    record({stage: name, start_ms: epoch, ms: Math.round(performance.now() - start)});
    return value;
}
async function newPage(browser) {
    const context = await browser.newContext({acceptDownloads: true, serviceWorkers: "block",
        viewport: {width: 1450, height: 1050}});
    await context.route("**/*", r => {
        const u = new URL(r.request().url());
        return /^https?:$/.test(u.protocol) && u.origin !== new URL(url).origin ? r.abort() : r.continue();
    });
    const page = await context.newPage();
    if (mode === "scientific") await page.addInitScript(() => {
        window.benchPayloads = [];
        const send = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.send = function(body) {
            if (body instanceof Blob) window.benchPayloads.push(body.size);
            return send.call(this,body);
        };
    });
    page.setDefaultTimeout(120000);
    await stage("browser-ready", async () => {
        const response = await page.goto(url);
        if (response.status() !== 200) throw Error("Unexpected root HTTP " + response.status());
        await page.waitForFunction(() => window.Shiny?.shinyapp?.isConnected() &&
            !!window.Shiny.shinyapp.$inputValues.BSmethod);
        await page.evaluate(() => {
            window.benchIdle = 0;
            $(document).on("shiny:idle", () => window.benchIdle++);
        });
    });
    return page;
}
async function upload(page, id, file, expected) {
    const size = fs.statSync(file).size;
    const requests = [];
    const capture = r => {
        if (r.request().method() === "POST" && /\/upload\//.test(new URL(r.url()).pathname))
            requests.push(r);
    };
    page.on("response", capture);
    let status;
    try {
        await stage("upload-" + id, async () => {
            const field = page.locator("#upload_" + id + " input[type=file]");
            const inputId = await field.getAttribute("id");
            await field.setInputFiles(file);
            const result = await page.waitForFunction(i => {
                const bar = document.querySelector("#" + i + "_progress .progress-bar");
                if (bar?.classList.contains("progress-bar-danger")) return bar.innerText.trim() || "Upload rejected";
                if (bar?.innerText.trim() === "Upload complete" && !document.getElementById(i).files.length)
                    return "Upload complete";
                return false;
            }, inputId);
            status = await result.jsonValue();
        });
    } finally {
        page.off("response", capture);
    }
    const posts = [];
    for (const r of requests) {
        const req = r.request();
        const sizes = await req.sizes();
        posts.push({http: r.status(), body_bytes: sizes.requestBodySize,
            content_length: await req.headerValue("content-length")});
    }
    const accepted = status === "Upload complete";
    const payloads = mode === "scientific" ? await page.evaluate(() => window.benchPayloads.splice(0)) : undefined;
    record({upload: id, bytes: size, limit, accepted, status, posts, xhr_blob_bytes: payloads});
    if (accepted !== expected || (accepted && !(posts.length === 1 && posts[0].http >= 200 && posts[0].http < 300)))
        throw Error("Unexpected upload outcome for " + id + " (" + status + ")");
}
async function button(page, id) {
    return clickAndWait(page, page.locator('#' + id));
}
async function clickAndWait(page, locator) {
    const idle = await page.evaluate(() => window.benchIdle);
    await locator.click();
    await page.waitForFunction(n => window.benchIdle > n, idle, {timeout: 880000});
}
async function control(page, id, value, radio = false) {
    if (radio) await page.locator("#" + id + ' input[value="' + value + '"]').check();
    else await page.locator("#" + id).evaluate((el,v) => el.selectize.setValue(v), value);
    await page.waitForFunction(([i,v]) => Shiny.shinyapp.$inputValues[i] === v, [id,value]);
}
async function boundary(browser) {
    for (const bytes of [limit - 1, limit, limit + 1]) {
        const page = await newPage(browser);
        const f = path.join(work, "boundary-" + bytes + ".txt");
        const prefix = "PatientID\tPadding\nSYN_BOUNDARY\t";
        fs.writeFileSync(f, prefix + "X".repeat(bytes - Buffer.byteLength(prefix) - 1) + "\n");
        await upload(page, "clinic", f, bytes <= limit);
        await page.context().close();
        fs.unlinkSync(f);
    }
}
async function compute(page, method, code, prefix = code) {
    await control(page, "BSmethod", method);
    await control(page, "k_subtypes", "5", true);
    if (code === "pam") {
        await page.locator("#hasClinical").check();
        await page.waitForFunction(() => {
            const v = Shiny.shinyapp.$inputValues;
            const selection = suffix => document.querySelector('#pam50_calibration select[id$="-' + suffix + '"]')?.value;
            return v.hasClinical === true && selection("calibration") === "Internal" && selection("internal") === "medianCtr";
        });
    }
    await page.waitForFunction(() => !document.querySelector("#download"));
    const runStart = performance.now();
    await stage(prefix + "-classify-to-export", async () => {
        await button(page, "run");
        const e = await page.locator("#analysis_error").innerText();
        if (e.trim()) throw Error("Package analysis error: " + e.slice(0,160));
        await page.locator("#download").waitFor();
    });
    await stage(prefix + "-plots-ready", () => page.waitForFunction(ids => ids.every(id => {
        const img = document.querySelector("#" + id + " img");
        return img?.complete && img.naturalWidth > 0;
    }), code === "auto" ? ["multi_plot"] : ["pie1","heat2"]));
    record({metric: prefix + "-click-through-decoded-plots", ms: Math.round(performance.now() - runStart)});
    const kinds = code === "pam" ? ["calls","full"] : ["calls"];
    if ((await page.getByRole("radio", {name: "Full metrics (incl. ROR)", exact: true}).count() > 0) !== (code !== "auto"))
        throw Error("Unexpected full export availability " + code);
    for (const kind of kinds) {
        await stage(prefix + "-" + kind + "-download", async () => {
            await control(page, "export_kind", kind, true);
            await page.waitForFunction(() => document.querySelector("#download")?.getAttribute("href")?.includes("download"));
            const next = page.waitForEvent("download");
            await page.locator("#download").click();
            const download = await next;
            if (!download.suggestedFilename().endsWith("-5class-" + kind + ".txt")) throw Error("Unexpected export filename");
            await download.saveAs(path.join(work,"exports",[mode,regime,prefix,kind].join("-") + ".tsv"));
        });
    }
}
async function main() {
    const browser = await chromium.launch({executablePath: process.env.BSR_CHROMIUM,
        args: ["--disable-background-networking","--no-first-run"]});
    try {
        if (mode === "boundary") return await boundary(browser);
        const page = await newPage(browser);
        await stage("workflow", async () => {
            await control(page,"is_raw_counts",regime === "raw" ? "raw" : "norm",true);
            for (const id of ["anno","clinic","GEX"]) {
                await upload(page,id,path.join(fixtureDir,id + ".txt"),id !== "GEX" || mode !== "admission");
            }
            if (mode === "admission") {
                await button(page,"map");
                await page.getByText(/Load the example or upload expression, clinical and annotation files before preprocessing/).first().waitFor();
                if (await page.locator("#input_coverage tbody tr, #download").count()) throw Error("Incomplete upload produced results");
                record({outcome:"incomplete inputs blocked before package parsing and Mapping"});
                return;
            }
            await stage("parse-preprocess-map-coverage",async () => {
                await button(page,"map");
                const error = await page.locator("#analysis_error").innerText();
                if (error.trim()) throw Error("Mapping error: " + error.slice(0,160));
                await page.locator("#input_coverage tbody tr").first().waitFor();
            });
            for (const [method,code] of [["PAM50","pam"],["sspbc","ssp"],["AUTO Mode","auto"]])
                await compute(page,method,code);
        });
        if (mode === "timing") {
            await compute(page, "sspbc", "ssp", "additional-ssp");
            for (const phase of ["first","cached"]) {
                if (phase === "cached") await button(page,'export_kind input[value="calls"]');
                await stage("ssp-ror-" + phase, async () => {
                    await clickAndWait(page,page.getByRole("radio", {name: "Full metrics (incl. ROR)", exact: true}));
                    await page.locator("#download").waitFor();
                    const next = page.waitForEvent("download");
                    await page.locator("#download").click();
                    const download = await next;
                    if (!download.suggestedFilename().endsWith("-5class-full.txt"))
                        throw Error("Unexpected SSP.ROR export");
                    await download.saveAs(path.join(work,"exports",regime+"-ror-"+phase+".tsv"));
                });
            }
        }
        await page.context().close();
    } finally { await browser.close(); }
}
main().catch(error => {
    console.error("BENCH ERROR", String(error.message).replace(/https?:\/\/[^\s]+/g,"[URL]").slice(0,600));
    process.exitCode = 1;
});
