// Host-owned Chrome runner. Both versions receive the same actions and assertions.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { readFile, realpath, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { chromium } from 'playwright-core';

const [baseline, candidate, output] = process.argv.slice(2);
const {issue, source, steps, files} = JSON.parse(readFileSync(0, 'utf8'));
const checks = ['text', 'value', 'count'];
const actions = ['fill', 'click', 'select', 'reload', ...checks];
if (!Array.isArray(steps) || !steps.length || steps.length > 45 || !checks.includes(steps.at(-1).action))
  throw new Error('Supply 1–45 browser steps ending in a visible result check (text, value or count)');
for (const step of steps) {
  if (!actions.includes(step.action) || (step.action !== 'reload' && !step.selector?.trim()) ||
      (!['click','reload'].includes(step.action) && typeof step.value !== 'string') ||
      (step.action === 'text' && !step.value.trim()) ||
      (step.action === 'count' && !/^\d+$/.test(step.value)))
    throw new Error('Invalid browser step: ' + JSON.stringify(step));
}
const mime = {html:'text/html', js:'text/javascript', mjs:'text/javascript', css:'text/css',
  png:'image/png', jpg:'image/jpeg', jpeg:'image/jpeg', svg:'image/svg+xml', webp:'image/webp',
  gif:'image/gif', ico:'image/x-icon', woff:'font/woff', woff2:'font/woff2', ttf:'font/ttf', json:'application/json'};
const chrome = process.env.CHROME_BIN || [
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','/usr/bin/google-chrome','/usr/bin/chromium'
].find(existsSync);
const browser = await chromium.launch({executablePath:chrome});
const origin = 'http://roster.test';
async function observe(directory, phase) {
  const root = await realpath(directory);
  const assets = new Map();
  const hashes = {};
  for (const file of files[phase]) {
    const filename = await realpath(path.join(root,file));
    if (!filename.startsWith(root + path.sep)) throw new Error('Asset outside workspace: ' + file);
    const bytes = await readFile(filename);
    assets.set('/'+file,bytes);
    hashes[file] = createHash('sha256').update(bytes).digest('hex');
  }
  const size = {width:1280,height:900};
  const recording = phase === 'after';
  const context = await browser.newContext({viewport:size,serviceWorkers:'block',
    ...(recording ? {recordVideo:{dir:output,size}} : {})});
  const result = {hashes, passed:false, completed:0};
  const page = await context.newPage();
  const video = page.video();
  page.setDefaultTimeout(4000);
  try {
    await context.route('**/*', route=>{
      const url = new URL(route.request().url());
      const key = url.pathname === '/' ? '/index.html' : decodeURIComponent(url.pathname);
      if (url.origin !== origin || !assets.has(key)) return route.abort();
      return route.fulfill({contentType:mime[path.extname(key).slice(1).toLowerCase()],body:assets.get(key)});
    });
    await page.goto(origin);
    for (const {action,selector,value} of steps) {
      const el = selector ? page.locator(selector) : null;
      switch (action) {
        case 'reload': await page.reload(); break;
        case 'fill': await el.fill(value); break;
        case 'click': await el.click(); break;
        case 'select': await el.selectOption(value); break;
        case 'count': assert.equal(await el.count(), Number(value)); break;
        case 'value': await el.waitFor({state:'visible'}); assert.equal(await el.inputValue(), value); break;
        case 'text': await el.waitFor({state:'visible'}); assert.ok((await el.innerText()).includes(value), 'Expected visible text: '+value); break;
      }
      result.completed++;
      if (recording) await page.waitForTimeout(250);
    }
    result.passed = true;
  } catch (error) {
    result.error = String(error.message).slice(0,600);
  }
  try {
    if (recording) await page.waitForTimeout(900);
    await page.screenshot({path:path.join(output,phase+'.png')});
  } finally { await context.close(); }
  if (video) await rename(await video.path(),path.join(output,'walkthrough.webm'));
  return result;
}
try {
  const before = await observe(baseline,'before');
  const after = await observe(candidate,'after');
  const manifest = {issue,source,steps,at:new Date().toISOString(),browser:browser.version(),before,after};
  await writeFile(path.join(output,'result.json'),JSON.stringify(manifest,null,2)+'\n');
  if (!after.passed) throw new Error('Candidate failed step '+(after.completed+1)+': '+after.error);
} finally { await browser.close(); }
