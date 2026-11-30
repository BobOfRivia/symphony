// One browser page records the baseline and both workspaces. The outer bar labels
// each observation; all inputs and assertions target the unmodified app iframe.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdtemp, readFile, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {createServer} from 'node:http';
import {execFileSync} from 'node:child_process';
import {chromium} from 'playwright-core';

const evidence=resolve(process.argv[2] || 'evidence/beads');
const ids=JSON.parse(await readFile(join(evidence,'ids.json')));
const scratch=await mkdtemp(join(tmpdir(),'beads-browser-'));
const assets=['index.html','roster.js','app.js','style.css'];
const hashes={};
const servers=[];
async function serve(handler){
  const server=createServer(handler);
  await new Promise(r=>server.listen(0,'127.0.0.1',r));servers.push(server);
  return 'http://127.0.0.1:'+server.address().port;
}
async function app(name,dir){
  const files=new Map();
  hashes[name]={};
  for(const file of assets){
    const bytes=await readFile(join(dir,file));
    files.set('/'+file,bytes);hashes[name][file]=createHash('sha256').update(bytes).digest('hex');
  }
  return serve((req,res)=>{
    const url=req.url==='/'?'/index.html':req.url;
    if(!files.has(url)){res.writeHead(404).end();return;}
    const type=url.endsWith('.html')?'text/html':url.endsWith('.js')?'text/javascript':'text/css';
    res.writeHead(200,{'Content-Type':type+'; charset=utf-8','Cache-Control':'no-store'}).end(files.get(url));
  });
}
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
const context=await browser.newContext({viewport:{width:1280,height:900},recordVideo:{dir:scratch,size:{width:1280,height:900}}});
const page=await context.newPage();
const video=page.video();
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const result={browser:browser.version(),at:new Date().toISOString(),ids,hashes,observations:{}};
try {
  const before=await app('before','frontend'), after=await app('candidate',join(evidence,'candidate'));
  const independent=await app('independent',join(evidence,'independent'));
  const shell=await serve((req,res)=>res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(`<style>*{box-sizing:border-box}body{margin:0;font-family:-apple-system,sans-serif}header{height:68px;display:flex;align-items:center;gap:22px;padding:0 38px;background:#e1ead8;color:#153b31}b{font-size:23px}span{font-size:18px}iframe{width:100%;height:calc(100vh - 68px);border:0}</style><header><b></b><span></span></header><iframe title="门店排班"></iframe>`));
  await page.goto(shell);
  async function caption(title,text){
    await page.locator('header').evaluate((el,[a,b])=>{el.querySelector('b').textContent=a;el.querySelector('span').textContent=b;},[title,text]);
  }
  const frame=page.frameLocator('iframe');
  async function open(url){
    await Promise.all([
      page.waitForEvent('framenavigated', {predicate: f=>f.parentFrame()===page.mainFrame() && f.url()===url+'/'}),
      page.locator('iframe').evaluate((el,src)=>{el.src=src;},url),
    ]);
    await frame.getByRole('button',{name:'导入员工'}).waitFor();
  }
  const rows=()=>frame.locator('tbody tr').evaluateAll(rs=>rs.map(r=>[r.cells[0].textContent,r.cells[1].textContent,r.querySelector('select').value]));
  async function readRoster(value){
    await frame.getByLabel('员工编号与姓名').fill(value);
    await pause(500);
    await frame.getByRole('button',{name:'导入员工'}).click();
    await pause(600);
  }
  await caption(ids.independent+' · 独立任务','打开独立工单产出的页面，检查输入格式提示。');
  await open(independent);
  assert.match(await frame.locator('#format').innerText(),/空行会自动跳过。/);
  result.observations.independentHint=await frame.locator('#format').innerText();
  await pause(1800);
  for(const [name,url] of [['before',before],['candidate',after]]){
    const title=name==='before'?'起始版本':ids.implementation+' · 恢复后的候选版本';
    await caption(title,'建立旧名册：陈晨排早班，周雨排晚班，吴桐未排班。');
    await open(url);
    await readRoster('E01,陈晨\nE02,周雨\nE03,吴桐');
    await frame.getByLabel('E01 班次',{exact:true}).selectOption('早班');
    await frame.getByLabel('E02 班次',{exact:true}).selectOption('晚班');
    await frame.getByRole('button',{name:'保存排班'}).click();
    await pause(1400);
    await caption(title,'重新导入：新名册只有何宁、陈晨，缺席的周雨已有晚班。');
    await readRoster('E04,何宁\nE01,陈晨');
    const imported=await rows();
    const expected=[['E04','何宁','未排班'],['E01','陈晨','早班']];
    if(name==='candidate')expected.push(['E02','周雨','晚班']);
    assert.deepEqual(imported,expected);
    await frame.getByRole('button',{name:'保存排班'}).click();
    await pause(550);
    await caption(title,'刷新已保存的页面，重新读取名单和班次。');
    await page.frames().find(f=>f.url().startsWith(url)).goto(url);
    await frame.locator('tbody tr').first().waitFor();
    assert.deepEqual(await rows(),expected);
    result.observations[name]={afterImport:imported,afterReload:await rows()};
    await caption(title,name==='before'?'刷新后 2 人：周雨的晚班丢失。':'刷新后 3 人：保留周雨晚班并追加在末尾，未排班的吴桐已移除。');
    await pause(2000);
    await page.screenshot({path:join(evidence,name+'-browser.png')});
  }
  await context.close();
  const source=await video.path();
  execFileSync(process.env.FFMPEG||'ffmpeg',['-y','-v','error','-i',source,'-c:v','libx264','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',join(evidence,'browser.mp4')]);
  // A second independent sample exercises ordered retention of both shift types.
  const extra=await browser.newPage();
  await extra.goto(after);
  const importExtra=async text=>{
    await extra.getByLabel('员工编号与姓名').fill(text);
    await extra.getByRole('button',{name:'导入员工'}).click();
  };
  await importExtra('B03,甲\nB01,乙\nB02,丙');
  await extra.getByLabel('B03 班次',{exact:true}).selectOption('晚班');
  await extra.getByLabel('B01 班次',{exact:true}).selectOption('早班');
  await importExtra('B04,丁');
  await importExtra('B99,甲\nB99,乙');
  assert.match(await extra.getByRole('status').textContent(),/重复/);
  await extra.getByRole('button',{name:'保存排班'}).click();
  await extra.reload();
  const ordered=await extra.locator('tbody tr').evaluateAll(rs=>rs.map(r=>[r.cells[0].textContent,r.querySelector('select').value]));
  assert.deepEqual(ordered,[['B04','未排班'],['B03','晚班'],['B01','早班']]);
  result.observations.orderedRetentionAfterInvalidImport=ordered;
  result.passed=true;
  await writeFile(join(evidence,'browser.json'),JSON.stringify(result,null,2)+'\n');
  console.log('Browser evidence verified:',JSON.stringify(result.observations));
} finally {
  await browser.close();
  for(const server of servers)server.close();
}
