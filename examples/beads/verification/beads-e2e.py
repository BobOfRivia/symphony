"""Exercise a fresh local Beads store with the real Symphony and Codex processes."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("project", type=Path, help="new disposable project directory")
parser.add_argument("output", type=Path, help="new evidence directory")
parser.add_argument("--port", type=int, default=18785)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
project, output = args.project.resolve(), args.output.resolve()
bd_bin = os.getenv("BD_BIN") or shutil.which("bd") or str(root / ".runtime/beads-bin/bd")
dashboard = f"http://127.0.0.1:{args.port}"
env = {**os.environ, "DO_NOT_TRACK": "1", "BD_BIN": bd_bin, "BEADS_PROJECT": str(project),
       "BEADS_DIR": str(project / ".beads")}
with socket.socket() as port_check:
    port_check.bind(("127.0.0.1", args.port))
project.mkdir(parents=True, exist_ok=False)
output.mkdir(parents=True, exist_ok=False)
frames = project / "capture"
frames.mkdir()
events = []
process = None


def cmd(*args, cwd=project, **kwargs):
    return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True, text=True, **kwargs).stdout


def bd(*args):
    return json.loads(cmd(bd_bin, "--json", "--actor", "demo-operator", *args))


def state():
    with urlopen(dashboard + "/api/v1/state", timeout=3) as res:
        return json.load(res)


def wait(check, seconds=300):
    end = time.monotonic() + seconds
    last_timeout = None
    while time.monotonic() < end:
        if process and process.poll() is not None:
            raise RuntimeError(f"Symphony exited ({process.returncode})")
        try:
            value = check()
        except (socket.timeout, ConnectionResetError) as exc:
            last_timeout = exc
            value = False
        if value:
            return value
        time.sleep(.4)
    raise TimeoutError(f"Condition timed out after {seconds}s") from last_timeout


def start():
    global process
    with (project / "symphony.log").open("a") as logfile:
        process = subprocess.Popen([sys.executable, root / "beads/run.py", "--port", str(args.port)],
                                   env=env, cwd=root, stdout=logfile, stderr=subprocess.STDOUT)
    def online():
        try:
            return state()
        except OSError:
            return False
    wait(online, 50)


def stop():
    global process
    if process and process.poll() is None:
        process.terminate()
        process.wait(timeout=30)
    process = None


def active(issue):
    return next((r for r in state()["running"] if r["issue_id"] == issue and r.get("session_id")), None)


def status(issue):
    return bd("show",issue)[0]["status"]


def snapshot(title, detail, online=True):
    running = state()["running"] if online else []
    fields = ("id","title","status","assignee","priority")
    rows = [{k:r.get(k) for k in fields} for r in bd("list","--all","--limit","0")]
    event = dict(at=datetime.now(timezone.utc).isoformat(), title=title, detail=detail,
                 issues=rows, online=online, ready=bd("ready","-l","symphony","--unassigned"),
                 running=[{k:r.get(k) for k in ("issue_id","issue_identifier","session_id","started_at","workspace_path")} for r in running])
    events.append(event)
    num = len(events)
    data = frames / f"{num:02d}.json"
    data.write_text(json.dumps(event,ensure_ascii=False))
    (output / "events.json").write_text(json.dumps(events,ensure_ascii=False,indent=2))
    cmd("node","verification/beads-frame.mjs",data,frames/f"{num:02d}.png",dashboard,cwd=root)
    print(title,flush=True)
    return event


def codex_pids(workspace):
    candidates = []
    for line in cmd("ps","-axo","pid=,comm=,args=").splitlines():
        parts=line.split(None,2)
        if len(parts)==3 and "codex" in parts[2] and " app-server" in parts[2]:
            candidates.append(parts[0])
    pids = []
    for pid in candidates:
        info = subprocess.run(["lsof","-a","-p",pid,"-d","cwd","-Fn"],capture_output=True,text=True)
        if f"n{workspace}" in info.stdout.splitlines():
            pids.append(int(pid))
    return pids


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    # Register the dependency before enabling dispatch via the label.
    cmd("git","init","-q")
    cmd(bd_bin,"init","--prefix","roster","--non-interactive","--skip-hooks","--skip-agents")
    cmd(bd_bin,"config","set","status.custom","in_review:wip")
    gate = bd("create","决定缺席员工班次的保留规则","-d","重导名册时，旧名册有班次但本次未出现的员工如何处理？等待业务决定。")["id"]
    feature = bd("create","重导名册时处理未出现的员工","-p","1","-d","实现前置工单确认的规则。保持表格和保存入口，保存并刷新后仍能看到相同编号、顺序、班次。")["id"]
    bd("dep","add",feature,gate)
    bd("update",feature,"--add-label","symphony")
    independent = bd("create","在导入提示中说明空行规则","-l","symphony","-d","在现有格式提示末尾追加完整句子「空行会自动跳过。」保留其他文字与界面。")["id"]
    ids = dict(decision=gate, implementation=feature, independent=independent)
    (output/"ids.json").write_text(json.dumps(ids,indent=2))
    assert [r["id"] for r in bd("ready","-l","symphony")] == [independent]
    ws = project / ".symphony/workspaces" / feature
    # Collect the initial graph from the CLI before the dispatcher starts.
    snapshot("等待业务决定，只有独立任务就绪","实现单依赖规则决定。独立文案任务可立即领取。",False)
    start()
    wait(lambda: active(independent))
    snapshot("独立任务先执行","独立任务已获得 Codex 会话，实现单仍在等待。")
    wait(lambda: status(independent) == "in_review")
    assert not ws.exists()
    indep_ws = ws.parent / independent
    assert "空行会自动跳过。" in (indep_ws/"index.html").read_text()
    snapshot("独立任务交回，实现单仍被阻塞","已核对独立工作区的提示文案；实现单尚无工作区。")
    answer = "按输入顺序列出新名册；缺席但已有早班或晚班的旧员工按旧顺序追加，保留班次。缺席且未排班的旧员工移除。"
    bd("close",gate,"--reason",answer)
    first = wait(lambda:active(feature))
    checkpoint = ws/"CHECKPOINT.md"
    wait(lambda:checkpoint.exists() and checkpoint.stat().st_size > 10)
    snapshot("决定已记录，实现任务开始","已关闭前置工单并写入规则。首个实现会话已创建恢复记录。")
    assert status(feature) == "in_progress"
    old_pids = codex_pids(ws)
    assert old_pids, "Expected a live Codex app-server in the first workspace"
    before = sha(checkpoint)
    first_inode = ws.stat().st_ino
    stop()
    wait(lambda:not set(codex_pids(ws)).intersection(old_pids),30)
    try:
        state()
    except OSError:
        pass
    else:
        raise AssertionError("Old dashboard is still online")
    snapshot("执行中停止 Symphony","旧 Codex 进程已退出，工单仍由 symphony 持有。",False)
    start()
    second = wait(lambda:active(feature))
    assert first["session_id"] != second["session_id"]
    assert before == sha(checkpoint) and first_inode == ws.stat().st_ino
    snapshot("原工单与工作区恢复","新会话接手同一目录；恢复记录的 SHA-256 与中断前一致。")
    wait(lambda:status(feature) == "in_review")
    wait(lambda:not state()["running"])
    assert before == sha(checkpoint)
    snapshot("两项研发工作都已交回","实现单和独立单均进入 in_review，活动执行数已归零。")
    hist=bd("history",feature,"--events")
    claims=[e for e in hist if e["event_type"] == "claimed"]
    reviews=[e for e in hist if e["event_type"] == "status_changed" and
             json.loads(e.get("new_value") or "{}").get("status") == "in_review"]
    assert len(claims) == len(reviews) == 1, "Expected one durable claim and one handoff"
    (output/"implementation-history.json").write_text(json.dumps(hist,ensure_ascii=False,indent=2))
    (output/"restart.json").write_text(json.dumps(dict(
        first=first["session_id"],second=second["session_id"],oldCodexPids=old_pids,
        oldProcessesExited=True,workspaceInode=first_inode,checkpointSha256=before,
        finalState=status(feature),decision=answer),ensure_ascii=False,indent=2))
    for issue, directory in [(feature,"candidate"),(independent,"independent")]:
        target=output/directory
        target.mkdir()
        names = ["app.js", "roster.js", "index.html", "style.css"]
        if issue == feature:
            names.append("CHECKPOINT.md")
        for name in names:
            shutil.copyfile(ws.parent/issue/name,target/name)
    ffmpeg=os.environ.get("FFMPEG","ffmpeg")
    cmd(ffmpeg,"-v","error","-framerate","1/4","-i",frames/"%02d.png","-vf","fps=25,format=yuv420p",
        "-c:v","libx264","-crf","17","-movflags","+faststart",output/"orchestration.mp4")
    print("Orchestration, restart and evidence passed",flush=True)


try:
    main()
finally:
    stop()
