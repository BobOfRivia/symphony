"""Host-owned visual evidence for the local Beads frontend workflow."""
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Thread
from urllib.request import urlopen

RUNNER = Path(__file__).with_name("capture.mjs")
WEB_TYPES = {".html", ".css", ".js", ".mjs", ".png", ".jpeg", ".jpg", ".gif", ".webp",
             ".svg", ".ico", ".woff", ".woff2", ".ttf", ".json"}
MEDIA = ("before.png", "after.png", "walkthrough.webm", "result.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class EvidenceHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        if not re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9._-]*/[0-9a-f]{64}/(?:before\.png|after\.png|walkthrough\.webm|result\.json)", self.path):
            self.send_error(404)
            return None
        return super().send_head()

    def log_message(self, *args):
        pass


def serve(project):
    state = project / ".symphony"
    directory = state / "evidence"
    directory.mkdir(parents=True, exist_ok=True)
    port_file = state / "media-port"
    port = int(port_file.read_text()) if port_file.exists() else int(os.getenv("BEADS_MEDIA_PORT", "0"))
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(EvidenceHandler, directory=str(directory)))
    port_file.write_text(str(server.server_port))
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def asset_hashes(folder):
    result = {}
    folder = folder.resolve(strict=True)
    for base, directories, files in os.walk(folder):
        directories[:] = [d for d in directories if not d.startswith(".") and d != "node_modules"]
        for name in files:
            file = Path(base) / name
            if name.startswith(".") or file.suffix.lower() not in WEB_TYPES:
                continue
            target = file.resolve(strict=True)
            if not target.is_relative_to(folder):
                raise ValueError(f"Asset outside workspace: {name}")
            result[file.relative_to(folder).as_posix()] = sha(target.read_bytes())
    if "index.html" not in result:
        raise ValueError("The local browser verifier needs a static index.html")
    return result


def capture(project, row, steps):
    criteria = row.get("acceptance_criteria") or ""
    authored = re.search(r"^```browser-steps\s*\n(.*?)\n```\s*$", criteria, re.MULTILINE | re.DOTALL)
    source = "工单验收条件" if authored else "执行者提交的验证步骤"
    if authored:
        steps = json.loads(authored[1])
    if not isinstance(steps, list) or not steps:
        raise ValueError("Provide browser steps for this issue, ending with an assertion")
    state = project / ".symphony"
    baseline = state / "baselines" / row["id"]
    if not baseline.exists():  # Workspaces created before baseline capture was introduced.
        baseline = Path(os.environ["FRONTEND_SEED"])
    candidate = state / "workspaces" / row["id"]
    before, after = asset_hashes(baseline), asset_hashes(candidate)
    request = dict(issue=row["id"], source=source, steps=steps,
                   files={"before": sorted(before), "after": sorted(after)})
    fingerprint = dict(request=request, baseline=before, candidate=after, runner=sha(RUNNER.read_bytes()))
    revision = sha(json.dumps(fingerprint, sort_keys=True).encode())
    parent = state / "evidence" / row["id"]
    parent.mkdir(parents=True, exist_ok=True)
    bundle = parent / revision
    if not bundle.exists():
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            stage = Path(tmp) / "bundle"
            stage.mkdir()
            run = subprocess.run(["node", RUNNER, baseline, candidate, stage], input=json.dumps(request),
                                 text=True, capture_output=True, timeout=150)
            if run.returncode:
                raise ValueError("Chrome verification failed: " + (run.stderr or run.stdout)[-1500:])
            result = json.loads((stage / "result.json").read_text())
            if (not result["after"]["passed"] or result["after"]["hashes"] != fingerprint["candidate"]
                    or result["before"]["hashes"] != fingerprint["baseline"]):
                raise ValueError("Candidate or baseline changed during verification")
            result["mediaSha256"] = {name: sha((stage / name).read_bytes()) for name in MEDIA[:-1]}
            (stage / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            stage.rename(bundle)
    result = json.loads((bundle / "result.json").read_text())
    port = (state / "media-port").read_text().strip()
    base = f"http://127.0.0.1:{port}/{row['id']}/{revision}"
    for name in MEDIA:
        expected = sha((bundle / name).read_bytes()) if name == "result.json" else result["mediaSha256"][name]
        with urlopen(f"{base}/{name}", timeout=5) as response:
            if sha(response.read()) != expected:
                raise ValueError("Published evidence differs from captured evidence")
    observation = ("初始版本也通过相同步骤。" if result["before"]["passed"] else
                   f"初始版本在第 {result['before']['completed'] + 1} 步未满足条件。")
    notes = (f"### 工单 {row['id']} 的自动浏览器验收\n\n"
             f"{source}，候选版通过全部 {len(steps)} 步。{observation}\n\n"
             f"[初始截图]({base}/before.png) · [候选截图]({base}/after.png) · "
             f"[操作录像]({base}/walkthrough.webm) · [步骤、断言和版本摘要]({base}/result.json)\n\n"
             f'<img src="{base}/after.png" alt="工单 {row["id"]} 的实测页面" width="400">')
    return notes, fingerprint["candidate"]
