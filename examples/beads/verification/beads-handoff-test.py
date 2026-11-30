"""Exercise the visual handoff, including a failed acceptance check, in a disposable Beads store."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
bd = os.environ.get("BD_BIN") or shutil.which("bd") or str(root / ".runtime/beads-bin/bd")
sys.path.insert(0, str(root / "beads"))

with tempfile.TemporaryDirectory() as tmp:
    project = Path(tmp).resolve()
    os.environ.update(BD_BIN=bd, BEADS_PROJECT=str(project), BEADS_DIR=str(project / ".beads"),
                      BEADS_MEDIA_PORT="0", FRONTEND_SEED=str(root / "frontend"), DO_NOT_TRACK="1")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run([bd, "init", "--prefix", "check", "--non-interactive", "--skip-hooks", "--skip-agents"],
                   cwd=project, capture_output=True, check=True)
    import tracker
    from evidence import serve

    tracker.bd("config", "set", "status.custom", "in_review:wip")
    gate = tracker.bd("create", "确认名册导入提示")["id"]
    check = dict(action="text", selector="#format", value="空行会自动跳过。")
    acceptance = "```browser-steps\n" + json.dumps([check]) + "\n```"
    issue = tracker.bd("create", "在页面展示空行规则", "--deps", gate, "-l", "symphony",
                       "--acceptance", acceptance)["id"]
    tracker.bd("close", gate, "--reason", "页面应说明空行会自动跳过。")
    tracker.claim(issue)
    workspace = project / ".symphony/workspaces" / issue
    shutil.copytree(root / "frontend", workspace)
    server = serve(project)
    try:
        easier_check = json.dumps([dict(action="text", selector="h1", value="门店排班")])
        try:
            tracker.review(issue, "已完成", easier_check)
        except ValueError as error:
            assert "Candidate failed step" in str(error), error
        else:
            raise AssertionError("A failing ticket-authored check reached review")
        assert tracker.show(issue)[0]["status"] == "in_progress"
        assert not tracker.show(gate)[0].get("notes")
        html = workspace / "index.html"
        html.write_text(html.read_text().replace("英文逗号分隔。", "英文逗号分隔。空行会自动跳过。"))
        for _ in range(2):
            assert tracker.review(issue, "已完成", easier_check)["state"] == "in_review"
        section = f"### 工单 {issue} 的自动浏览器验收"
        assert all(tracker.show(key)[0]["notes"].count(section) == 1 for key in (issue, gate))
        manifest, = (project / ".symphony/evidence" / issue).glob("*/result.json")
        observed = json.loads(manifest.read_text())
        assert not observed["before"]["passed"] and observed["after"]["passed"]
        assert observed["steps"] == [check]
        print("Passed: failed acceptance blocked handoff; corrected candidate published once on both issues")
    finally:
        server.shutdown()
        server.server_close()
