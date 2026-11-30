#!/usr/bin/env python3
"""Run one local Symphony dispatcher per Beads store. Send TERM for a graceful restart."""
import fcntl
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from evidence import serve

root = Path(__file__).resolve().parents[1]
runtime = root / ".runtime"
project = Path(os.environ["BEADS_PROJECT"]).resolve()
store = project / ".beads"
if not (store / "metadata.json").is_file():
    sys.exit(f"Missing initialized Beads store at {store}")
bd = os.environ.get("BD_BIN") or shutil.which("bd") or str(runtime / "beads-bin/bd")
if not Path(bd).is_file():
    sys.exit("Install bd 1.3.4 or set BD_BIN to its absolute path")
env = {**os.environ, "BEADS_PROJECT": str(project), "BD_BIN": str(Path(bd).resolve()),
       "BEADS_HELPER": str(root / "beads/tracker.py"), "FRONTEND_SEED": os.environ.get("FRONTEND_SEED", str(root / "frontend")),
       "SYMPHONY_WORKSPACE_ROOT": str(project / ".symphony/workspaces"), "DO_NOT_TRACK": "1"}
binary = root.parents[1] / "elixir/bin/symphony"
if not binary.is_file():
    sys.exit("Build the fork's Elixir executable with mix build in elixir/")
with (store / "symphony-dispatch.lock").open("a") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("A Symphony dispatcher already owns this Beads store")
    media = serve(project)
    print(f"Evidence service: http://127.0.0.1:{media.server_port}", flush=True)
    child = subprocess.Popen([binary, "--i-understand-that-this-will-be-running-without-the-usual-guardrails",
                              "--logs-root", str(project / ".symphony/logs"), root / "beads/WORKFLOW.md",
                              *sys.argv[1:]], env=env, cwd=root, start_new_session=True, pass_fds=(lock.fileno(),))

    def stop(_signum, _frame):
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    sys.exit(child.wait())
