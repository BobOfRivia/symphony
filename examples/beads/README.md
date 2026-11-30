# Beads with browser evidence

This example connects Symphony to a local Beads store and runs a static roster application in one workspace per issue. The host captures the initial page when the workspace is created. When Codex calls `beads_submit_for_review`, the host replays the same browser steps against the initial and candidate files in separate Chrome contexts. A passing candidate gets before and after screenshots, a WebM recording, and a JSON report with assertions and file hashes. Notes on the issue and its closed direct blockers link to the evidence.

## Start a local project

Use Elixir 1.19.x with OTP 28, Python 3.9+, Node.js, Chrome or Chromium, a signed-in Codex CLI and Beads 1.3.4. Make `bd` available on PATH or set `BD_BIN` to an absolute executable path. Set `CHROME_BIN` if Chrome is installed in a nonstandard location. The launcher uses POSIX file locks.

From the repository root:

```sh
(cd elixir && mix setup && mix build)
cd examples/beads
npm ci
node node_modules/playwright-core/cli.js install ffmpeg

export BEADS_PROJECT="$(mktemp -d)"
git -C "$BEADS_PROJECT" init -q
bd -C "$BEADS_PROJECT" init --prefix roster --non-interactive --skip-agents --skip-hooks
bd -C "$BEADS_PROJECT" config set status.custom in_review:wip
bd -C "$BEADS_PROJECT" create 'Explain blank lines in the roster import hint' \
  --labels symphony --acceptance 'The format hint says that blank lines are skipped.'
python3 beads/run.py --port 18785
```

For an existing project, include `in_review:wip` alongside any existing custom statuses. Only label issues for dispatch after setting their dependencies. An open blocking issue prevents dispatch. A closed blocker's decision is included in the task prompt. A restarted dispatcher can reclaim its own in-progress workspace.

Open the local Symphony dashboard at `http://127.0.0.1:18785/`. To browse the same store in beads-ui, run `(cd "$BEADS_PROJECT" && npx beads-ui@0.12.6 start --host 127.0.0.1 --port 18788)` and open `http://127.0.0.1:18788/#/issues`. Issue Notes render the evidence links and an inline screenshot. The launcher serves artifacts on loopback while it runs and persists its evidence port in `.symphony/media-port`. Files remain in `.symphony/evidence/` inside the project. `FRONTEND_SEED` can point to another self-contained static application with an `index.html`.

## Acceptance and verification

Natural-language tickets let the worker propose browser steps. A fenced `browser-steps` JSON array in the issue's acceptance criteria takes precedence. Each step has an `action` and, when applicable, a CSS `selector` and string `value`. Supported actions are `fill`, `click`, `select`, `reload`, `text`, `value` and `count`. Finish with an assertion. A failing candidate stays in progress.

Run the focused handoff test from this directory:

```sh
python3 verification/beads-handoff-test.py
```

The test uses a fresh embedded Beads store and real Chrome. It checks that a failing ticket-authored assertion prevents handoff, then checks that the corrected candidate publishes once on both the implementation and decision issues. For a live Codex run covering dependency release and a controlled restart, use `python3 verification/beads-e2e.py NEW_PROJECT NEW_EVIDENCE --port 18785` with an available port, `lsof` and an FFmpeg executable on PATH.
