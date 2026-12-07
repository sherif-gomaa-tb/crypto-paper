"""Railway launcher for Claude (formerly cryptobot): copies code to the persistent volume, forwards 0.0.0.0:$PORT to the app on 127.0.0.1:$INNER,
runs the app (restarting it if it dies) and the watchdog every 5 minutes."""
import json, os, shutil, socket, subprocess, sys, threading, time
from pathlib import Path

SRC = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", "/data"))
RUN = DATA / "app"
RUN.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get("PORT", "8080"))
INNER = 8081 if PORT != 8081 else 8082      # منفذ داخلي للتطبيق، حتى لا يتعارض مع منفذ Railway
for f in list(SRC.glob("*.py")) + [SRC / "index.html", SRC / "HANDOFF.md"]:
    if f.name != "railway_start.py":
        shutil.copy2(f, RUN / f.name)

cfg_path = RUN / "config.json"
cfg = {}
if cfg_path.exists():
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
if not cfg:
    cfg = {"mode": "paper"}
    pw = os.environ.get("DASH_PASSWORD", "")
    if pw:
        cfg["password"] = pw          # app.py hashes it on first load and removes the plain text
print("LAUNCHER v2", flush=True)
env_pw = os.environ.get("DASH_PASSWORD", "")
if env_pw:
    cfg["password"] = env_pw          # app.py يحولها إلى بصمة ويحذف النص الصريح
    cfg.pop("password_hash", None)    # بصمة قديمة لا تطابق كلمة المرور الحالية
changed = False
if cfg.get("host") != "127.0.0.1" or cfg.get("port") != INNER:
    cfg["host"], cfg["port"] = "127.0.0.1", INNER    # التطبيق داخلياً، والممر وحده يسمع على منفذ Railway
    changed = True
deploy = SRC / "deploy.json"          # قائمة العملات ورأس المال الوهمي، يقرأها المشغّل فقط
if deploy.exists():
    try:
        wanted = json.loads(deploy.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        wanted = {}
    syms = wanted.get("symbols") if isinstance(wanted, dict) else wanted
    if isinstance(syms, list) and syms and cfg.get("symbols") != syms:
        cfg["symbols"] = syms
        changed = True
        print("UNIVERSE", len(syms), "pairs", flush=True)
    budget = wanted.get("budget_usdt") if isinstance(wanted, dict) else None
    if budget and cfg.get("budget_usdt") != budget:
        cfg["budget_usdt"] = budget
        changed = True
        print("BUDGET", budget, flush=True)
    for key in ("trade_fraction", "max_trade_fraction", "max_open_positions", "max_deployment_pct",
                "take_profit_pct", "stop_loss_pct", "profit_start_equity",
                "profit_target_equity", "stop_equity", "profit_target_pct", "profit_deadline",
                "step_entries", "step_size_usd", "halt_test"):
        val = wanted.get(key) if isinstance(wanted, dict) else None
        if val is not None and cfg.get(key) != val:
            cfg[key] = val
            changed = True
            print("CFG", key, val, flush=True)
if changed:
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
print("PROXY", PORT, "->", INNER, "mode", cfg.get("mode"), flush=True)

import urllib.request, urllib.error
for u in ("https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT","https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=2","https://api.bybit.com/v5/market/tickers?category=spot&symbol=BTCUSDT"):
    try:
        print("PROBE", u[:40], urllib.request.urlopen(u, timeout=10).status, flush=True)
    except urllib.error.HTTPError as e:
        print("PROBE", u[:40], e.code, e.read()[:120], flush=True)
    except Exception as e:
        print("PROBE", u[:40], "ERR", e, flush=True)


def backup_loop():
    """نسخة احتياطية كل ساعة إلى مستودع GitHub الخاص (إن وُجدت بيانات الاعتماد)."""
    time.sleep(90)
    while True:
        subprocess.run([sys.executable, str(RUN / "backup.py"), "push"], cwd=RUN)
        time.sleep(3600)


def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            s.close()


def serve():
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", PORT)); srv.listen(64)
    while True:
        c, _ = srv.accept()
        try:
            u = socket.create_connection(("127.0.0.1", INNER), timeout=5)
        except OSError:
            c.close(); continue
        threading.Thread(target=pipe, args=(c, u), daemon=True).start()
        threading.Thread(target=pipe, args=(u, c), daemon=True).start()


def dog():
    while True:
        time.sleep(300)
        subprocess.run([sys.executable, str(RUN / "watchdog.py")], cwd=RUN)


if os.environ.get("STATE_BACKUP_TOKEN"):
    subprocess.run([sys.executable, str(RUN / "backup.py"), "restore"], cwd=RUN)
    threading.Thread(target=backup_loop, daemon=True).start()

threading.Thread(target=serve, daemon=True).start()
threading.Thread(target=dog, daemon=True).start()
while True:
    subprocess.run([sys.executable, str(RUN / "app.py")], cwd=RUN)
    print("app exited, restarting in 15s", flush=True)
    time.sleep(15)

