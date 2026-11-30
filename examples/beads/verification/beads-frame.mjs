// Composite the live Symphony panel and fields read from the same Beads store.
import { chromium } from 'playwright-core';
import { readFile } from 'node:fs/promises';
const [data, output, dashboard] = process.argv.slice(2);
const event = JSON.parse(await readFile(data));
const browser = await chromium.launch({executablePath: process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
try {
  const page = await browser.newPage({viewport: {width: 1440, height: 900}, deviceScaleFactor: 1});
  let panel;
  if (event.online) {
    await page.goto(dashboard);
    const section = page.locator('section, article').filter({has: page.getByRole('heading', {name: 'Running sessions', exact:true})}).last();
    panel = await section.screenshot();
  }
  await page.setContent(`<meta charset=utf-8><style>
    *{box-sizing:border-box} body{margin:0;padding:32px 45px;background:#f5f6f2;color:#173f39;font:21px -apple-system,"PingFang SC",sans-serif}
    h1{font-size:36px;margin:6px 0 4px} .time,small{color:#53635e;font-size:17px} h2{font-size:19px;margin:25px 0 8px}
    table{width:100%;border-collapse:collapse;background:white} th,td{text-align:left;border-bottom:1px solid #d9e0da;padding:11px} th{font-size:16px;color:#50675e}
    code{background:#e1ebdf;padding:3px 8px;border-radius:4px;font-size:19px} pre{font:18px/1.55 Menlo,monospace;white-space:pre-wrap;margin:8px 0}
    img{max-width:100%;max-height:270px;object-fit:contain;object-position:left top} .note{font-size:20px;margin:10px 0}
    </style><div class=time id=when></div><h1 id=title></h1><p class=note id=detail></p>
    <h2>Beads 工单 <small>· bd list --all --json</small></h2><table><thead><tr><th>工单</th><th>目标</th><th>状态</th><th>执行者</th></tr></thead><tbody></tbody></table>
    <p>可派工 <code id=ready></code></p><h2>Symphony 原生运行面板</h2><div id=panel></div><pre id=session></pre>`);
  await page.evaluate(({e, png}) => {
    const set=(id,str)=>document.getElementById(id).textContent=str;
    set('when', new Date(e.at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})+' · 本机实测');
    set('title',e.title);set('detail',e.detail);set('ready',e.ready.map(r=>r.id).join('  ') || '无');
    const table=document.querySelector('tbody');
    for(const r of e.issues){const tr=table.insertRow();for(const val of [r.id,r.title,r.status,r.assignee||'—']) tr.insertCell().textContent=val;}
    if(png){const img=new Image();img.src='data:image/png;base64,'+png;document.querySelector('#panel').append(img);}
    else set('panel', e.running === undefined || !e.issues.some(row => row.status === 'in_progress') ? '调度器尚未启动。' : '调度器已停止，状态接口已断开。');
    set('session',(e.running||[]).map(r=>r.issue_identifier+'  ·  '+r.session_id).join('\n'));
  },{e:event,png:panel?.toString('base64')});
  await page.evaluate(async()=>{await document.fonts.ready; await Promise.all([...document.images].map(i=>i.decode()));});
  await page.screenshot({path:output});
} finally {await browser.close();}
