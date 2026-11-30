"""Host-side Beads v1.3.4 commands used by Symphony and its before_run hook."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import fcntl
from datetime import datetime, timezone
import evidence

LABEL = "symphony"
ACTOR = "symphony"
PROJECT = Path(os.environ["BEADS_PROJECT"]).resolve()
BD = os.environ.get("BD_BIN", "bd")


def bd(*args, missing_ok=False):
    env = {**os.environ, "BEADS_DIR": str(PROJECT / ".beads"), "BEADS_ACTOR": ACTOR,
           "DO_NOT_TRACK": "1"}
    p = subprocess.run([BD, "--sandbox", "--json", *args], cwd=PROJECT, env=env,
                       capture_output=True, text=True, timeout=20)
    if p.returncode:
        if missing_ok and '"error": "no issues found matching the provided IDs"' in p.stdout:
            return []
        raise RuntimeError(f"bd {args[0]} exited {p.returncode}: {p.stderr.strip()[:400]}")
    return json.loads(p.stdout)


def ready():
    return bd("ready", "--label", LABEL, "--unassigned", "--limit", "0")


def owned(row):
    return row["status"] == "in_progress" and row.get("assignee") == ACTOR


def show(issue):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", issue):
        raise ValueError("Not a safe Beads ID")
    rows = bd("show", issue, missing_ok=True)
    if rows and rows[0]["id"] != issue:
        raise ValueError("Beads resolved a different ID")
    return rows


def decorate(row, eligible):
    deps = [d for d in row.get("dependencies", []) if d.get("dependency_type") == "blocks"]
    blockers = [d for d in deps if d["status"] != "closed"]
    parts = [row.get(key) for key in ("description", "design", "acceptance_criteria", "notes")]
    for dep in deps:
        if dep["status"] == "closed":
            parts.append(f"前置工单 {dep['id']} · {dep['title']}\n结论：{dep.get('close_reason') or '未填写'}")
    return {**row, "description": "\n\n".join(filter(None, parts)), "blocked_by": blockers,
            "eligible": eligible and not blockers and LABEL in row.get("labels", [])}


def candidates(states):
    rows = ready() if "open" in states else []
    for state in set(states) - {"open"}:
        args = ["list", "--label", LABEL, "--limit", "0", "--status", state]
        if state == "in_progress":
            args.extend(["--assignee", ACTOR])
        rows.extend(bd(*args))
    return [decorate(row, row["status"] == "open" or owned(row)) for row in rows]


def refresh(ids):
    pending = None
    result = []
    for issue in ids:
        for row in show(issue):
            eligible = owned(row)
            if row["status"] == "open":
                if pending is None:
                    pending = {item["id"] for item in ready()}
                eligible = issue in pending
            item = decorate(row, eligible)
            if owned(row) and item["eligible"]:
                expires = row.get("lease_expires_at")
                if not expires or (datetime.fromisoformat(expires.replace("Z", "+00:00")) -
                                   datetime.now(timezone.utc)).total_seconds() < 90:
                    bd("heartbeat", issue)
            result.append(item)
    return result


def claim(issue):
    rows = refresh([issue])
    if not rows or not rows[0]["eligible"]:
        raise ValueError("Issue is no longer eligible")
    if not owned(rows[0]):
        bd("update", issue, "--claim")
    row, = refresh([issue])
    if not owned(row) or not row["eligible"]:
        raise ValueError("Issue changed during claim")
    return {"id": issue, "state": row["status"]}


def seed(issue):
    if not show(issue):
        raise ValueError("Unknown issue")
    parent = PROJECT / ".symphony/baselines"
    parent.mkdir(parents=True, exist_ok=True)
    baseline = parent / issue
    if not baseline.exists():
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            snapshot = Path(tmp) / "baseline"
            snapshot.mkdir()
            for name in evidence.asset_hashes(Path.cwd()):
                (snapshot / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(Path.cwd() / name, snapshot / name)
            snapshot.rename(baseline)
    return {"baseline": issue}


def review(issue, summary, steps_json="[]"):
    row, = show(issue)
    if not summary.strip() or len(summary) > 2000 or LABEL not in row.get("labels", []):
        raise ValueError("Expected a routed issue and a short review summary")
    if row["status"] == "in_review" and row.get("assignee") == ACTOR:
        return {"id": issue, "state": "in_review"}
    if not owned(row) or not decorate(row, True)["eligible"]:
        raise ValueError("Issue no longer belongs to this dispatcher")
    notes, hashes = evidence.capture(PROJECT, row, json.loads(steps_json))
    current, = show(issue)
    if not owned(current) or not decorate(current, True)["eligible"] or current.get("revision") != row.get("revision"):
        raise ValueError("Issue changed during verification; retry with current acceptance criteria")
    for dep in current.get("dependencies", []):
        if dep.get("dependency_type") == "blocks" and dep["status"] == "closed":
            parent, = show(dep["id"])
            if notes not in (parent.get("notes") or ""):
                bd("update", parent["id"], "--if-status", "closed", "--append-notes",
                   "下游工单对当前决定的执行结果\n\n" + notes)
    if evidence.asset_hashes(PROJECT / ".symphony/workspaces" / issue) != hashes:
        raise ValueError("Workspace changed after verification; resubmit the current version")
    bd("update", issue, "--if-status", "in_progress", "--if-assignee", ACTOR,
       "--status", "in_review", "--append-notes", summary + "\n\n" + notes)
    saved, = show(issue)
    if saved["status"] != "in_review" or saved.get("assignee") != ACTOR or notes not in (saved.get("notes") or ""):
        raise ValueError("Could not confirm the review handoff")
    return {"id": issue, "state": "in_review"}


if __name__ == "__main__":
    op, *args = sys.argv[1:]
    try:
        if op == "candidates":
            value = candidates(args)
        elif op == "refresh":
            value = refresh(args)
        elif op == "claim":
            value = claim(*args)
        elif op == "seed":
            value = seed(*args)
        elif op == "review":
            with (PROJECT / ".symphony/review.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                value = review(*args)
        else:
            raise ValueError("Unknown tracker action")
        print(json.dumps(value, ensure_ascii=False))
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
