const { chromium } = require('playwright-core');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const work = process.env.BSR_TEST_DIR;
const url = 'http://127.0.0.1:3838/';

// The pinned server logs the exact reactive flag immediately before calling Mapping().
// Read only these boolean records while the worker and its private log still exist.
function mappingRecords() {
    const read = `find /var/log/shiny-server -type f -name '*.log' -exec grep -nHE 'Mapping\\(\\) -> RawCounts = (TRUE|FALSE)$' {} \\; `;
    return new Set(execFileSync('docker', ['exec', process.env.BSR_SERVER_CONTAINER,
        'sh', '-ec', read], {encoding: 'utf8'}).trim().split('\n').filter(Boolean));
}

async function settled(page) {
    await page.waitForFunction(() => !document.documentElement.classList.contains('shiny-busy'));
}
async function checkDataset(browser, id) {
    const ctx = await browser.newContext({acceptDownloads: true, serviceWorkers: 'block',
        viewport: {width: 1450, height: 1050}});
    try {
        await ctx.route('**/*', route => {
            const u = new URL(route.request().url());
            return /^https?:$/.test(u.protocol) && u.origin !== new URL(url).origin
                ? route.abort() : route.continue();
        });
        const page = await ctx.newPage();
        page.setDefaultTimeout(120000);
        const navigationStart = Date.now();
        // Diagnostics are limited to a fresh session, before loading any dataset.
        const startupErrors = [];
        const startupFailures = [];
        const sockets = {opened: 0, closed: 0, errors: 0};
        const onError = e => startupErrors.push(e.message.slice(0, 240));
        const onSocket = socket => {
            sockets.opened++;
            socket.on('close', () => sockets.closed++);
            socket.on('socketerror', () => sockets.errors++);
        };
        const onFailure = request => startupFailures.push([request.failure()?.errorText,
            new URL(request.url()).pathname]);
        const onResponse = response => {
            if (response.status() >= 400)
                startupFailures.push([response.status(), new URL(response.url()).pathname]);
        };
        page.on('pageerror', onError);
        page.on('response', onResponse);
        page.on('requestfailed', onFailure);
        page.on('websocket', onSocket);
        const response = await page.goto(url);
        const title = await page.title();
        console.log(id, 'root_http=' + response.status(), 'expected_title=' + (title === 'iBreastSubtypeR'));
        try {
            if (!response.ok()) throw Error('App document failed');
            await page.getByRole('heading', {name: 'iBreastSubtypeR', exact: true}).waitFor();
            await page.waitForFunction(() => window.Shiny?.shinyapp?.isConnected());
            await page.locator('#load_example_step1').waitFor();
            await page.waitForFunction(() => !!window.Shiny.shinyapp.$inputValues.BSmethod);
        } catch (error) {
            console.error('Fresh session diagnostics', JSON.stringify({
                startupErrors, startupFailures, sockets,
                state: await page.evaluate(() => ({
                    title: document.title, shiny: typeof window.Shiny,
                    connected: window.Shiny?.shinyapp?.isConnected?.() ?? false,
                    selected: document.querySelector('#BSmethod')?.value,
                    chip: document.querySelector('#auto_chip')?.textContent?.trim().slice(0, 160),
                    disconnected: !!document.querySelector('#shiny-disconnected-overlay'),
                    inputs: Object.keys(window.Shiny?.shinyapp?.$inputValues || {}).length,
                    scriptPaths: [...document.scripts].filter(s => s.src).map(s => new URL(s.src).pathname)
                }))
            }));
            throw error;
        } finally {
            page.off('pageerror', onError);
            page.off('response', onResponse);
            page.off('requestfailed', onFailure);
            page.off('websocket', onSocket);
        }
        console.log(id, 'navigation_to_connected_ms=' + (Date.now() - navigationStart));
        await page.getByRole('heading', {name: 'iBreastSubtypeR', exact: true}).waitFor();
        await page.waitForFunction(() => {
            const logo = document.querySelector('img[alt="BreastSubtypeR logo"]');
            return logo?.complete && logo.naturalWidth > 0;
        });
        if (id === 'OSLO') {
            await page.locator('#load_example_step1').click();
            await page.getByText(/Example files loaded/).waitFor();
        } else {
            await page.locator('#is_raw_counts input[value="raw"]').check();
            for (const [input, suffix] of Object.entries({
                GEX: 'GEX_RawCounts', clinic: 'clinical', anno: 'anno'
            })) {
                const filename = path.join(work, 'tcga', 'TCGABRCAsub_' + suffix + '.txt');
                await page.locator('#' + input).setInputFiles(filename);
                await page.waitForFunction(input => {
                    const bar = document.querySelector('#' + input + '_progress .progress-bar');
                    if (bar?.classList.contains('progress-bar-danger')) throw Error('Packaged upload rejected');
                    return bar?.innerText.trim() === 'Upload complete' &&
                        document.getElementById(input).files.length === 0;
                }, input);
            }
        }
        await settled(page);
        const previous = mappingRecords();
        await page.locator('#map').click();
        await page.locator('#input_coverage tbody tr').first().waitFor();
        const fresh = [...mappingRecords()].filter(line => !previous.has(line));
        const expectedRaw = id === 'TCGA' ? 'TRUE' : 'FALSE';
        if (fresh.length !== 1 || !fresh[0].endsWith('RawCounts = ' + expectedRaw))
            throw Error('Missing or unexpected server Mapping RawCounts for ' + id);
        console.log('PASS', id, 'Mapping RawCounts=' + expectedRaw);
        // Use the same selectize binding and visible radio/checkbox inputs as the package.
        await page.locator('#BSmethod').evaluate(el => el.selectize.setValue('PAM50'));
        await page.locator('#hasClinical').check();
        await page.waitForFunction(() => {
            const inputs = window.Shiny.shinyapp.$inputValues;
            return inputs.BSmethod === 'PAM50' && inputs.hasClinical === true &&
                inputs.k_subtypes === '5' && inputs.internal === 'medianCtr' &&
                inputs.calibration === 'Internal';
        });
        await settled(page);
        await page.locator('#run').click();
        await page.locator('#download').waitFor();
        await page.waitForFunction(() => ['pie1','heat2'].every(id => {
            const img = document.querySelector('#'+id+' img');
            return img?.complete && img.naturalWidth > 0;
        }));
        for (const kind of ['calls','full']) {
            await page.locator('#export_kind input[value="' + kind + '"]').check();
            await page.waitForFunction(k => window.Shiny.shinyapp.$inputValues.export_kind === k, kind);
            await settled(page);
            await page.waitForFunction(() => document.querySelector('#download')?.getAttribute('href')?.includes('download'));
            const downloadEvent = page.waitForEvent('download');
            await page.locator('#download').click();
            const download = await downloadEvent;
            if (!download.suggestedFilename().endsWith('-5class-' + kind + '.txt'))
                throw Error('Unexpected download filename for '+id+' '+kind);
            await download.saveAs(path.join(work, id + '-' + kind + '.tsv'));
        }
        console.log('PASS', id, 'logo, mapping, PAM50, two plots and two browser downloads',
            'workflow_ms=' + (Date.now() - navigationStart));
    } finally { await ctx.close(); }
}
async function main() {
    if (!fs.statSync(work).isDirectory()) throw Error('Expected a disposable test directory');
    const browser = await chromium.launch({
        executablePath: process.env.BSR_CHROMIUM, headless: true,
        args: ['--disable-background-networking', '--no-first-run']
    });
    try {
        for (const id of ['OSLO','TCGA']) await checkDataset(browser, id);
    } finally { await browser.close(); }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
