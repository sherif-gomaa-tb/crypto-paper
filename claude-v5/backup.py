"""نسخة احتياطية لحالة البوت في مستودع GitHub خاص، واستعادتها عند الإقلاع.

لا يلمس أي قاعدة تداول: ينسخ ملفات الحالة كما هي إلى المستودع فقط.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
TOKEN = os.environ.get("STATE_BACKUP_TOKEN", "")
REPO = os.environ.get("STATE_BACKUP_REPO", "")
EXTRA = ("alloc_paper.json", "config.json", "heartbeat.json")


def _req(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                 "User-Agent": "cryptobot-backup", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read() or b"{}")


def collect(state_dir):
    d = Path(state_dir)
    out = {}
    for f in sorted(d.glob("state_paper_*.json")) + [d / n for n in EXTRA]:
        if f.is_file():
            out[f.name] = f.read_text(encoding="utf-8")
    return out


def put(path, text, message):
    body = {"message": message, "content": base64.b64encode(text.encode()).decode()}
    try:
        body["sha"] = _req(f"/repos/{REPO}/contents/{path}")["sha"]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    return _req(f"/repos/{REPO}/contents/{path}", "PUT", body)


def push(state_dir):
    if not (TOKEN and REPO):
        print("BACKUP skipped: STATE_BACKUP_TOKEN/REPO missing", flush=True)
        return 1
    files = collect(state_dir)
    if not files:
        print("BACKUP skipped: no state files", flush=True)
        return 1
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    day = time.strftime("%Y%m%d", time.gmtime())
    payload = json.dumps({"saved_at": stamp, "files": files}, ensure_ascii=False)
    r = put("state/latest.json", payload, f"state snapshot {stamp}")
    put(f"state/daily/{day}.json", payload, f"daily snapshot {day} {stamp}")
    print(f"BACKUP ok files={len(files)} bytes={len(payload)} sha={r['commit']['sha']}", flush=True)
    return 0


def restore(state_dir):
    d = Path(state_dir)
    if list(d.glob("state_paper_*.json")):
        print("RESTORE skipped: state already on the volume", flush=True)
        return 1
    if not (TOKEN and REPO):
        print("RESTORE skipped: STATE_BACKUP_TOKEN/REPO missing", flush=True)
        return 1
    try:
        blob = _req(f"/repos/{REPO}/contents/state/latest.json")
    except urllib.error.HTTPError as e:
        print(f"RESTORE skipped: nothing in the repo ({e.code})", flush=True)
        return 1
    data = json.loads(base64.b64decode(blob["content"]).decode())
    n = 0
    for name, text in (data.get("files") or {}).items():
        if name.startswith("state_paper_") or name in EXTRA:
            (d / name).write_text(text, encoding="utf-8")
            n += 1
    print(f"RESTORE ok files={n} saved_at={data.get('saved_at')}", flush=True)
    return 0


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "push"
    target = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("DATA_DIR", "/data") + "/app"
    sys.exit(push(target) if action == "push" else restore(target))

