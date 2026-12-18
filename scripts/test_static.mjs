// Smoke-test the actual browser, with a loopback copy or an Azure HTTPS origin.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFile, readdir} from 'node:fs/promises';
import {createServer} from 'node:http';
import path from 'node:path';
import {chromium} from '../.cache/az-web/node_modules/playwright/index.mjs';

const site = path.resolve(process.argv[2]);
const config = JSON.parse(await readFile(path.join(site,'staticwebapp.config.json')));
const types = {'.html':'text/html', '.svg':'image/svg+xml', '.css':'text/css', '.txt':'text/plain', '.json':'application/json', ...config.mimeTypes};
const archive = JSON.parse(await readFile(path.join(site,'archive.json')));
const pdfs = (await readdir(path.join(site,'pdf'))).sort();
assert.deepEqual(pdfs, archive.documents.map(doc => doc.source_id + '.pdf').sort());
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const server = createServer(async (req, res) => {
  try {
    const file = path.resolve(site, req.url === '/' ? 'index.html' : '.' + req.url);
    if (!file.startsWith(site + path.sep)) throw Error('outside');
    const content = await readFile(file);
    res.writeHead(200, {...config.globalHeaders,'Content-Type': types[path.extname(file)]});
    res.end(content);
  } catch { res.writeHead(404).end(); }
});
const live = process.argv[3];
if (live) assert.match(live, /^https:\/\/[a-z0-9.-]+\.azurestaticapps\.net$/);
else await new Promise(resolve => server.listen(0, '127.0.0.1',resolve));
const base = live || 'http://127.0.0.1:' + server.address().port;
const browser = await chromium.launch({headless:true});
try {
  const page = await browser.newPage({viewport:{width:1280,height:960}});
  const errors = [];
  const requests = [];
  page.on('pageerror', e => errors.push(e.name));
  page.on('console', m => {if (m.type()==='error') errors.push(m.text().slice(0,180));});
  page.on('request', r => requests.push(r.url()));
  page.setDefaultTimeout(120000);
  const response = await page.goto(base + '/');
  assert.equal(response.status(), 200);
  assert(response.headers()['content-security-policy']?.includes("default-src 'self'"));
  await page.waitForSelector('#prompts button');
  assert.equal(await page.locator('#prompts button').count(),3);
  assert((await page.textContent('#stats')).includes(archive.documents.length + ' PDFs'));
  await page.screenshot({path:'.cache/desktop.png',fullPage:true});
  assert(!requests.some(u => u.endsWith('.wasm')));
  const query = page.locator('#query');
  await query.fill('geoscience lecturer');
  await page.locator('[value=keywords]').click();
  assert((await page.locator('article').first().innerText()).toLowerCase().includes('geoscience'));
  assert((await page.locator('article mark').count())>0);
  await page.locator('#clear').click();
  await page.setViewportSize({width:375, height:812});
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({path:'.cache/mobile.png',fullPage:true});
  for (let i=0;i<archive.examples.length;i++) {
    await page.locator('#prompts button').nth(i).click();
    assert(await page.locator('article').count()>0);
    await page.locator('#clear').click();
  }
  assert(!requests.some(u => u.endsWith('.wasm')));
  console.log('Passed desktop, mobile, keyword search and all examples');
  const ask = async question => {
    await query.fill(question);
    await page.locator('[value=ask]').click();
    await page.waitForFunction(()=> /related to|couldn’t|could not|enough evidence/.test(document.querySelector('#status').textContent));
  };
  await ask('Which positions teach geoscience?');
  assert((await page.locator('article').count()) > 0, 'No semantic result');
  const citation = await page.locator('article a').first().getAttribute('href');
  const [url,anchor] = citation.split('#');
  assert.match(anchor,/^page=\d+$/);
  const source = path.basename(url,'.pdf');
  const doc = archive.documents.find(row => row.source_id === source);
  assert(doc && archive.chunks.some(c=>c.source_id === source && c.page === Number(anchor.slice(5))));
  assert((await page.locator('article').first().innerText()).toLowerCase().includes('geoscience'));
  await page.screenshot({path:'.cache/results.png',fullPage:true});
  await ask('What is the best chocolate cake recipe?');
  assert((await page.textContent('#status')).includes('enough evidence'));
  assert.equal(await page.locator('article').count(),0);
  assert(requests.some(u=>u.endsWith('.wasm')));
  assert(requests.every(u=>u.startsWith(base + '/') && !u.includes('?')));
  assert.deepEqual(errors, []);
  console.log('Passed browser BGE search, PDF page reference, abstention and same-origin requests');
  const index = await page.request.get(base+'/archive.json');
  assert.equal(sha(await index.body()),sha(await readFile(path.join(site,'archive.json'))));
  for (let i=0; i<archive.documents.length; i+=4) {
    await Promise.all(archive.documents.slice(i,i+4).map(async d => {
      const pdf = await page.request.get(base + '/pdf/' + d.source_id + '.pdf');
      assert.equal(pdf.status(),200);
      assert(pdf.headers()['content-type'].startsWith('application/pdf'));
      assert.equal(sha(await pdf.body()),d.content_hash);
      await pdf.dispose();
    }));
  }
  assert.equal((await page.request.get(base + '/.env')).status(),404);
  assert.equal((await page.request.get(base + '/local_data/manifest.json')).status(),404);
  console.log('Verified archive, ' + archive.documents.length + ' PDF hashes and exclusion of private paths');
} catch (err) {
  console.error(err.name, err.message.slice(0,280));
  process.exitCode=1;
} finally {
  await browser.close();
  server.close();
}
