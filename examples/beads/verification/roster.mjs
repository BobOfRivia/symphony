import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import path from 'node:path';
import { chromium } from 'playwright-core';

const [app = 'frontend', output = '.runtime/verification'] = process.argv.slice(2);
const assets = new Map();
const hashes = {};
const mime = { html: 'text/html', css: 'text/css', js: 'text/javascript' };
for (const name of ['index.html', 'style.css', 'app.js', 'roster.js']) {
  const content = await readFile(path.join(app, name));
  assets.set('/' + name, content);
  hashes[name] = createHash('sha256').update(content).digest('hex');
}
const server = createServer((req, res) => {
  const route = req.url === '/' ? '/index.html' : req.url;
  if (!assets.has(route)) { res.writeHead(404).end(); return; }
  res.setHeader('Content-Type', mime[route.split('.').pop()] + '; charset=utf-8');
  res.end(assets.get(route));
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const chrome = process.env.CHROME_BIN ||
  ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium'].find(existsSync);
const result = { passed: false, observedAt: new Date().toISOString(), hashes, checks: [] };
let browser;
try {
  await mkdir(output, { recursive: true });
  browser = await chromium.launch({ executablePath: chrome });
  result.browser = browser.version();
  const page = await browser.newPage({ viewport: { width: 1200, height: 820 } });
  page.setDefaultTimeout(5000);
  const url = 'http://127.0.0.1:' + server.address().port;
  await page.route('**/*', route => new URL(route.request().url()).origin === url ? route.continue() : route.abort());
  await page.goto(url);
  const fill = async text => {
    await page.getByLabel('员工编号与姓名').fill(text);
    await page.getByRole('button', { name: '导入员工' }).click();
  };
  const ids = () => page.locator('tbody tr td:first-child').allTextContents();
  const shift = id => page.getByRole('combobox', { name: id + ' 班次', exact: true });
  const staff = Array.from({ length: 24 }, (_, i) => ['S' + String(i + 1).padStart(2, '0'), '员工' + (i + 1)]);
  const lines = staff.map(row => row.join(','));
  await fill(lines.slice(0, 2).join('\n'));
  await shift('S01').selectOption('早班');
  await page.getByRole('button', { name: '保存排班' }).click();
  await fill([...lines.slice(0, 18), '', '   ', ...lines.slice(18), ''].join('\r\n'));
  result.importedIds = await ids();
  assert.deepEqual(result.importedIds, staff.map(([id]) => id), '导入后的全部编号和顺序');
  assert.deepEqual(await page.locator('tbody tr td:nth-child(2)').allTextContents(), staff.map(([, name]) => name));
  assert.equal(await shift('S01').inputValue(), '早班');
  result.checks.push('24 个编号、姓名、顺序与已有早班一致');
  for (const [bad, pattern] of [['S01,甲\n\nS01,乙', /重复/], ['S01,甲\n\nS25', /格式/]]) {
    await fill(bad);
    assert.match(await page.getByRole('status').textContent(), pattern);
    assert.deepEqual(await ids(), result.importedIds);
    assert.equal(await shift('S01').inputValue(), '早班');
  }
  result.checks.push('空行后的重复编号和缺失姓名均被拒绝，原班次保留');
  await shift('S24').selectOption('晚班');
  await page.getByRole('button', { name: '保存排班' }).click();
  await page.reload();
  assert.deepEqual(await ids(), result.importedIds);
  assert.equal(await shift('S01').inputValue(), '早班');
  assert.equal(await shift('S24').inputValue(), '晚班');
  result.checks.push('刷新后仍有 24 人，S01 早班、S24 晚班');
  await page.setViewportSize({width: 390, height: 844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  result.checks.push('390px 视口无横向溢出');
  await page.setViewportSize({width: 1200, height: 820});
  await fill('A101,陈晨\nA102,周雨\n\nA103,吴桐\nA104,林晓');
  await shift('A103').selectOption('晚班');
  await page.getByRole('button', {name: '保存排班'}).click();
  await page.screenshot({path: path.join(output, 'preview.png')});
  result.passed = true;
} catch (error) {
  result.error = error.message;
  process.exitCode = 1;
} finally {
  await browser?.close();
  server.close();
  await writeFile(path.join(output, 'result.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(JSON.stringify(result, null, 2));
}
