"""Browse a local Beads project's issues on loopback using bd's read-only commands."""
import argparse
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote, urlsplit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("project", type=Path)
parser.add_argument("--port", type=int, default=18787)
args = parser.parse_args()
project = args.project.resolve()
bd = os.getenv("BD_BIN") or shutil.which("bd") or Path(__file__).resolve().parents[1] / ".runtime/beads-bin/bd"


def read(*command):
    env = {**os.environ, "BEADS_DIR": str(project / ".beads"), "DO_NOT_TRACK": "1"}
    return json.loads(subprocess.check_output([bd, "--readonly", "--json", *command],
                                              cwd=project, env=env, timeout=15))


def issue_link(row):
    return f'<a href="/issues/{quote(row["id"], safe="")}">{escape(row["id"])} · {escape(row["title"])}</a>'


def issue_page(row):
    fields = (("说明", "description"), ("关闭原因", "close_reason"), ("交回记录", "notes"))
    sections = [f'<h2>{label}</h2><p>{escape(row[key])}</p>' for label, key in fields if row.get(key)]
    for dep in row.get("dependencies", []):
        label = "前置工单" if dep.get("dependency_type") == "blocks" else "关联工单"
        sections.append(f'<h2>{label}</h2>{issue_link(dep)}')
    for comment in read("comments", row["id"]) or []:
        sections.append(f'<h2>{escape(comment["author"])} 的评论</h2><p>{escape(comment["text"])}</p>')
    return (f'<a href="/">全部工单</a><h1>{escape(row["title"])}</h1>'
            f'<p>{escape(row["id"])} · {escape(row["status"])}</p>' + "".join(sections))


class View(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == "/":
                rows = read("list", "--all", "--limit", "0")
                body = "<h1>Beads 工单</h1>" + "".join(
                    f'<article>{issue_link(r)}<small>{escape(r["status"])}</small></article>' for r in rows)
            elif re.fullmatch(r"/issues/[A-Za-z0-9][A-Za-z0-9_.-]*", path):
                issue = path.split("/")[-1]
                rows = read("show", issue)
                if not rows or rows[0]["id"] != issue:
                    return self.send_error(404)
                body = issue_page(rows[0])
            else:
                return self.send_error(404)
        except (OSError, subprocess.SubprocessError, ValueError):
            return self.send_error(503, "Beads query unavailable")
        html = ('''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Beads 工单</title>
<style>body{margin:48px auto;padding:0 24px;max-width:800px;background:#fafbf7;color:#17372e;
font:17px/1.6 system-ui,sans-serif}h1{font-size:2rem}h2{font-size:1.15rem;margin:1.6em 0 .35em}
article{padding:18px 0;border-bottom:1px solid #ccd6cf}small{display:block;color:#55695b}
a{color:#185c4a}p{white-space:pre-wrap;overflow-wrap:anywhere}</style><main>'''
                + body + '</main></html>').encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", args.port), View).serve_forever()
