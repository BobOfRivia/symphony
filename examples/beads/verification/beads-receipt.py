"""Link local acceptance evidence to the matching Beads issues and verify the readback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.request import urlopen


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--media-url", help="HTTP base URL serving this evidence directory to beads-ui")
    args = parser.parse_args()
    project = args.project.resolve()
    evidence = args.evidence.resolve()
    root = Path(__file__).resolve().parents[1]
    bd = os.getenv("BD_BIN") or shutil.which("bd") or root / ".runtime/beads-bin/bd"

    def query(*argv):
        cmd = [bd, "--sandbox", "--actor", "browser-review", "--json", *argv]
        env = {**os.environ, "BEADS_DIR": str(project / ".beads"), "DO_NOT_TRACK": "1"}
        return json.loads(subprocess.check_output(cmd, cwd=project, env=env, text=True))

    ids = read(evidence / "ids.json")
    browser = read(evidence / "browser.json")
    regression = read(evidence / "roster-regression.json")
    history = read(evidence / "implementation-history.json")
    if not (browser["passed"] and regression["passed"] and ids == browser["ids"]
            and regression["hashes"] == browser["hashes"]["candidate"]):
        raise ValueError("Acceptance results do not match the candidate")
    claims = sum(e["event_type"] == "claimed" for e in history)
    handoffs = sum(e["event_type"] == "status_changed"
                   and json.loads(e.get("new_value") or "{}").get("status") == "in_review"
                   for e in history)
    if (claims, handoffs) != (1, 1):
        raise ValueError("Unexpected number of claims or handoffs")

    assets = ["browser.mp4", "orchestration.mp4", "before-browser.png", "candidate-browser.png",
              "browser.json", "restart.json", "roster-regression.json", "implementation-history.json", "events.json"]
    hashes = {name: digest(evidence / name) for name in assets}
    comments = {}

    def record_comment(issue, body):
        existing = query("comments", issue) or []
        if not any(c["text"] == body for c in existing):
            query("comments", "add", issue, body)
        saved = [c for c in query("comments", issue) if c["text"] == body and c["issue_id"] == issue]
        if len(saved) != 1:
            raise ValueError(f"Could not verify a unique evidence comment on {issue}")
        comments[issue] = saved[0]

    gate = ids["decision"]
    decision, = query("show", gate)
    feature, = query("show", ids["implementation"])
    rule = read(evidence / "restart.json")["decision"]
    if (decision["status"] != "closed" or decision.get("close_reason") != rule or
            not any(dep["id"] == gate and dep["dependency_type"] == "blocks"
                    for dep in feature.get("dependencies", []))):
        raise ValueError("Decision, dependency and tested rule must match")
    closing, = [event for event in query("history", gate, "--events")
                if event["issue_id"] == gate and event["event_type"] == "closed"
                and event["new_value"] == rule and event["actor"] == "demo-operator"]
    audit = "decision-close.json"
    (evidence / audit).write_text(json.dumps(closing, ensure_ascii=False, indent=2) + "\n")
    hashes[audit] = digest(evidence / audit)
    decision_files = [audit, "browser.mp4", "orchestration.mp4", "before-browser.png", "candidate-browser.png"]
    media = {}
    if args.media_url:
        for name in decision_files:
            url = args.media_url.rstrip("/") + "/" + name
            with urlopen(url, timeout=10) as response:
                if hashlib.sha256(response.read()).hexdigest() != hashes[name]:
                    raise ValueError(f"Served file differs from accepted evidence: {name}")
            media[name] = url

    for role, folder in [("implementation", "candidate"), ("independent", "independent")]:
        issue = ids[role]
        row, = query("show", issue)
        if row["id"] != issue or row["status"] != "in_review":
            raise ValueError(f"Expected the original issue in review: {issue}")
        workspace = project / ".symphony/workspaces" / issue
        for file, expected in browser["hashes"][folder].items():
            if digest(workspace / file) != expected or digest(evidence / folder / file) != expected:
                raise ValueError(f"The tested version differs from {issue}/{file}")
        if role == "implementation":
            note = ("独立 Chrome 验收通过。同一份名册重导并刷新后，旧版剩 2 人，候选版有 3 人，"
                    "周雨晚班保留，未排班的吴桐移除。24 人排班回归通过。受控重启中记录到一次认领、"
                    "两个先后运行的会话、一次待审交回。")
            files = assets
        else:
            note = "独立 Chrome 验收通过。前端录像开头可见此工单的导入提示「空行会自动跳过。」"
            files = ["browser.mp4", "orchestration.mp4", "browser.json"]
        links = [f"{name}  {(evidence / name).as_uri()}  SHA-256 {hashes[name]}" for name in files]
        body = "\n".join([note, *links])
        record_comment(issue, body)

    provenance = "本轮规则由测试脚本模拟业务方，以 demo-operator 身份写入。"
    outcome = "同一份名册重导、保存并刷新后，旧版丢失周雨的晚班；候选版保留该晚班，移除缺席且未排班的吴桐。"
    record_comment(gate, "\n".join([provenance, f"工单 {feature['id']} 实现了这条规则。{outcome}",
                                    *[f"{name}  {(evidence / name).as_uri()}  SHA-256 {hashes[name]}"
                                      for name in decision_files]]))
    if media:
        # beads-ui renders Markdown in Notes, while comments display plain text.
        section = "\n\n".join([
            "### 决定来源与执行证据", provenance + " " + rule,
            f"[Beads 原始关闭事件]({media[audit]})",
            outcome,
            f"[播放修复前后对比录像]({media['browser.mp4']}) · "
            f"[播放依赖解除与派工录像]({media['orchestration.mp4']})",
            f"[修复前截图]({media['before-browser.png']}) · [修复后截图]({media['candidate-browser.png']})",
            f'<img src="{media["candidate-browser.png"]}" alt="候选版刷新后保留周雨晚班" width="400">',
        ])
        if section not in (decision.get("notes") or ""):
            query("update", gate, "--if-status", "closed", "--append-notes", section)
        saved, = query("show", gate)
        if saved["status"] != "closed" or saved["close_reason"] != rule or (saved.get("notes") or "").count(section) != 1:
            raise ValueError("Could not verify the decision's evidence links")
    result = {"comments": comments, "sha256": hashes, "claims": claims, "reviewTransitions": handoffs}
    (evidence / "review-receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Evidence comments verified for", ", ".join(comments))


if __name__ == "__main__":
    main()
