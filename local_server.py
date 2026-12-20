#!/usr/bin/env python3
"""play.1yeol.com 로컬 서버 — Cloudflare Pages Functions 와 동일한 /api 계약(SQLite) + public/ 정적 서빙.

실행:
  python3 local_server.py --port 8787 --db local.db
테스트에서 import 해서 make_server() 로 띄운다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import sqlite3
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
SCHEMA = ROOT / "schema.sql"

SITE_URL = "https://play.1yeol.com"
SITE_NAME = "미니게임 허브"
ADSENSE_CLIENT = "ca-pub-3132562341790872"
ADSENSE_SLOTS = {"top": "1126050140", "mid": "7499886808", "bottom": "9906044944"}
BASELINE_WEIGHT = 200
RATE_LIMIT_DEFAULT = 200

GAMES = {
    "reaction": {"lowerBetter": True, "min": 50, "max": 60000, "decimals": 0},
    "sequence": {"lowerBetter": True, "min": 0.5, "max": 3600, "decimals": 2},
    "memory": {"lowerBetter": False, "min": 0, "max": 30, "decimals": 0},
}
GAME_KEYS = list(GAMES.keys())
KST = timezone(timedelta(hours=9))

_db_lock = threading.Lock()


# ───────────────────────────── 시각/수치 헬퍼 ─────────────────────────────

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def utc_iso_before(seconds: float) -> str:
    dt = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def kst_day_start_iso() -> str:
    now = datetime.now(KST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return start.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def round_to(value: float, d: int = 0) -> float:
    p = 10 ** d
    return math.floor(value * p + 0.5) / p if value >= 0 else -math.floor(-value * p + 0.5) / p


def round1(value):
    if value is None or value == "":
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        return None
    return math.floor(n * 10 + 0.5) / 10 if n >= 0 else -math.floor(-n * 10 + 0.5) / 10


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


# ───────────────────────────── 점수 규칙 (JS와 동일) ─────────────────────────────

def grade_reaction(ms):
    if ms <= 200:
        return "lightning"
    if ms <= 240:
        return "eagle"
    if ms <= 290:
        return "good"
    if ms <= 350:
        return "slow"
    return "turtle"


def grade_sequence(sec):
    if sec <= 15:
        return "lightning"
    if sec <= 22:
        return "great"
    if sec <= 30:
        return "good"
    if sec <= 45:
        return "slow"
    return "turtle"


def grade_memory(level):
    if level >= 8:
        return "genius"
    if level >= 6:
        return "great"
    if level >= 4:
        return "good"
    if level >= 2:
        return "growing"
    return "start"


def grade_for(game, value):
    if game == "reaction":
        return grade_reaction(value)
    if game == "sequence":
        return grade_sequence(value)
    if game == "memory":
        return grade_memory(value)
    return "good"


def normal_cdf(z):
    x = abs(z)
    tt = 1 / (1 + 0.2316419 * x)
    d = 0.3989423 * math.exp(-x * x / 2)
    p = d * tt * (0.3193815 + tt * (-0.3565638 + tt * (1.781478 + tt * (-1.821256 + tt * 1.330274))))
    return 1 - p if z > 0 else p


def baseline_percentile(game, value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 50.0
    if not math.isfinite(v):
        return 50.0
    p = 50.0
    if game == "reaction":
        p = 100 * (1 - normal_cdf((v - 273) / 50))
    elif game == "sequence":
        p = 100 * (1 - normal_cdf(math.log(max(v, 0.1) / 25) / 0.35))
    elif game == "memory":
        p = 100 / (1 + math.exp(-(v - 5) * 0.9))
    return clamp(p, 0.5, 99.5)


def blended_percentile(base_p, beaten, stored_count, weight=BASELINE_WEIGHT):
    n = max(0, int(stored_count or 0))
    b = clamp(int(beaten or 0), 0, n)
    if n <= 0:
        return clamp(base_p, 0.5, 99.5)
    return clamp((base_p * weight + b * 100) / (weight + n), 0.5, 99.5)


def top_from_percentile(percentile):
    return int(clamp(round_half_up(100 - percentile), 1, 99))


def round_half_up(x):
    # JS Math.round 와 같은 방식 (음수 없음)
    return math.floor(x + 0.5)


def validate_score(body):
    game = body.get("game").strip() if isinstance(body.get("game"), str) else ""
    if game not in GAME_KEYS:
        return {"code": "validation", "message": "게임 종류가 올바르지 않아요.", "field": "game"}
    g = GAMES[game]
    value = body.get("value")
    if isinstance(value, str) and value.strip() != "":
        try:
            value = float(value)
        except ValueError:
            value = None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return {"code": "validation", "message": "점수가 올바르지 않아요.", "field": "value"}
    value = float(value)
    if not math.isfinite(value):
        return {"code": "validation", "message": "점수가 올바르지 않아요.", "field": "value"}
    if game == "memory" and value != int(value):
        return {"code": "validation", "message": "레벨은 정수여야 해요.", "field": "value"}
    value = round_to(value, g["decimals"])
    if value < g["min"] or value > g["max"]:
        return {"code": "validation", "message": f"점수는 {g['min']}~{g['max']} 범위여야 해요.", "field": "value"}
    if game == "memory":
        value = int(value)
    lang = body.get("lang").strip().lower() if isinstance(body.get("lang"), str) else "ko"
    if lang != "en":
        lang = "ko"
    return {"code": "ok", "data": {"game": game, "value": value, "lang": lang}}


def avg_for_game(game, avg):
    if avg is None:
        return None
    try:
        n = float(avg)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        return None
    return round_to(n, 2 if GAMES[game]["decimals"] == 2 else 0)


def rate_limit(env_limit):
    try:
        n = int(env_limit)
        return n if n > 0 else RATE_LIMIT_DEFAULT
    except (TypeError, ValueError):
        return RATE_LIMIT_DEFAULT


# ───────────────────────────── DB ─────────────────────────────

def connect(db_path):
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def db_first(conn, sql, params=()):
    cur = conn.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row is not None else None


def db_all(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def game_stats(conn, game):
    g = GAMES[game]
    row = db_first(
        conn,
        "SELECT COUNT(*) AS n, AVG(value) AS avg_value, MIN(value) AS min_value, MAX(value) AS max_value FROM scores WHERE game = ?",
        (game,),
    )
    today = db_first(
        conn,
        "SELECT COUNT(*) AS n FROM scores WHERE game = ? AND created_at >= ?",
        (game, kst_day_start_iso()),
    )
    count = int(row["n"] or 0) if row else 0
    best = None
    if count > 0:
        raw = row["min_value"] if g["lowerBetter"] else row["max_value"]
        best = round_to(float(raw), g["decimals"])
    return {
        "count": count,
        "todayCount": int(today["n"] or 0) if today else 0,
        "avg": avg_for_game(game, row["avg_value"]) if count > 0 else None,
        "best": best,
    }


def percentile_for(conn, game, value):
    g = GAMES[game]
    cmp_op = ">" if g["lowerBetter"] else "<"
    beaten_row = db_first(
        conn,
        f"SELECT COUNT(*) AS n FROM scores WHERE game = ? AND value {cmp_op} ?",
        (game, value),
    )
    total_row = db_first(conn, "SELECT COUNT(*) AS n FROM scores WHERE game = ?", (game,))
    stored = int(total_row["n"] or 0) if total_row else 0
    beaten = int(beaten_row["n"] or 0) if beaten_row else 0
    base = baseline_percentile(game, value)
    percentile = round1(blended_percentile(base, beaten, stored, BASELINE_WEIGHT))
    return {"percentile": percentile, "basePercentile": round1(base), "beaten": beaten, "stored": stored}


# ───────────────────────────── API 핸들러 ─────────────────────────────

class Api:
    def __init__(self, db_path, env=None):
        self.db_path = str(db_path)
        self.env = env or {}

    def _limit(self):
        return rate_limit(self.env.get("RATE_LIMIT_PER_HOUR"))

    def handle(self, method, path, query, body, client_ip):
        if path == "/api/health":
            if method != "GET":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            try:
                conn = connect(self.db_path)
                try:
                    row = db_first(conn, "SELECT 1 AS ok")
                finally:
                    conn.close()
                ok = bool(row and int(row["ok"]) == 1)
                return (200 if ok else 200), {"ok": ok, "db": "ok" if ok else "error", "runtime": "local-sqlite"}
            except Exception:
                return 200, {"ok": False, "db": "error", "runtime": "local-sqlite"}
        if path == "/api/config":
            if method != "GET":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            return 200, {
                "ok": True,
                "siteUrl": SITE_URL,
                "siteName": SITE_NAME,
                "adsense": {"client": ADSENSE_CLIENT, "enabled": True, "slots": dict(ADSENSE_SLOTS)},
                "games": GAME_KEYS,
                "baselineWeight": BASELINE_WEIGHT,
                "rateLimitPerHour": self._limit(),
            }
        if path == "/api/stats":
            if method != "GET":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            game = (query.get("game") or [""])[0].strip()
            if game and game not in GAME_KEYS:
                return self.err(400, "validation", "게임 종류가 올바르지 않아요.", {"fields": {"game": "게임 종류가 올바르지 않아요."}})
            keys = [game] if game else GAME_KEYS
            conn = connect(self.db_path)
            try:
                stats = {}
                total = 0
                for k in keys:
                    s = game_stats(conn, k)
                    stats[k] = s
                    total += s["count"]
            finally:
                conn.close()
            return 200, {"ok": True, "stats": stats, "total": total}
        if path == "/api/percentile":
            if method != "GET":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            game = (query.get("game") or [""])[0].strip()
            value_raw = (query.get("value") or [None])[0]
            if game not in GAME_KEYS:
                return self.err(400, "validation", "게임 종류가 올바르지 않아요.", {"fields": {"game": "게임 종류가 올바르지 않아요."}})
            validated = validate_score({"game": game, "value": value_raw})
            if validated["code"] != "ok":
                return self.err(400, "validation", validated["message"], {"fields": {validated.get("field", "value"): validated["message"]}})
            value = validated["data"]["value"]
            conn = connect(self.db_path)
            try:
                p = percentile_for(conn, game, value)
                s = game_stats(conn, game)
            finally:
                conn.close()
            return 200, {
                "ok": True,
                "game": game,
                "value": value,
                "percentile": p["percentile"],
                "top": top_from_percentile(p["percentile"]),
                "grade": grade_for(game, value),
                "total": s["count"],
                "avg": s["avg"],
                "best": s["best"],
            }
        if path == "/api/scores":
            if method != "POST":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            if not isinstance(body, dict):
                return self.err(400, "invalid_json", "요청 형식이 올바르지 않아요.")
            if isinstance(body.get("website"), str) and body.get("website").strip():
                return self.err(400, "spam", "요청을 처리할 수 없어요.")
            validated = validate_score(body)
            if validated["code"] != "ok":
                return self.err(400, "validation", validated["message"], {"fields": {validated.get("field", "value"): validated["message"]}})
            game, value, lang = validated["data"]["game"], validated["data"]["value"], validated["data"]["lang"]
            key = hashlib.sha256(f"{client_ip or 'local'}|play-scores-v1".encode()).hexdigest()[:32]
            with _db_lock:
                conn = connect(self.db_path)
                try:
                    recent = db_first(
                        conn,
                        "SELECT COUNT(*) AS n FROM rate_events WHERE client_key = ? AND action = 'score' AND created_at >= ?",
                        (key, utc_iso_before(3600)),
                    )
                    if int(recent["n"] or 0) >= self._limit():
                        return self.err(429, "rate_limited", "기록이 너무 많아요. 잠시 후 다시 시도해 주세요.")
                    now = utc_now()
                    conn.execute("INSERT INTO rate_events (client_key, action, created_at) VALUES (?, 'score', ?)", (key, now))
                    conn.execute("INSERT INTO scores (game, value, lang, created_at) VALUES (?, ?, ?, ?)", (game, value, lang, now))
                    conn.commit()
                    p = percentile_for(conn, game, value)
                    s = game_stats(conn, game)
                finally:
                    conn.close()
            top = top_from_percentile(p["percentile"])
            return 201, {
                "ok": True,
                "game": game,
                "value": value,
                "percentile": p["percentile"],
                "top": top,
                "grade": grade_for(game, value),
                "total": s["count"],
                "avg": s["avg"],
                "best": s["best"],
                "message": "기록을 저장했어요.",
            }
        return self.err(404, "not_found", "없는 API 주소예요.")

    @staticmethod
    def err(status, code, message, extra=None):
        data = {"ok": False, "error": code, "message": message}
        if extra:
            data.update(extra)
        return status, data


def make_handler(api: Api, public_dir: pathlib.Path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(public_dir), **kwargs)

        def log_message(self, *args):
            pass

        def _send_json(self, status, data):
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def _api(self, method):
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = urllib.parse.parse_qs(parsed.query)
            body = None
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                if len(raw) > 20000:
                    self._send_json(413, {"ok": False, "error": "too_large", "message": "요청이 너무 커요."})
                    return
                if raw:
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except Exception:
                        self._send_json(400, {"ok": False, "error": "invalid_json", "message": "요청 형식이 올바르지 않아요."})
                        return
                else:
                    body = {}
            status, data = api.handle(method, path, query, body, self.headers.get("CF-Connecting-IP") or "127.0.0.1")
            self._send_json(status, data)

        def do_OPTIONS(self):
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path.startswith("/api/"):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()
                return
            self.send_response(404)
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path.startswith("/api/"):
                return self._api("GET")
            clean = parsed.path
            if clean in ("/privacy", "/en/privacy"):
                clean = clean + ".html"
            self.path = clean + (("?" + parsed.query) if parsed.query else "")
            return super().do_GET()

        def do_HEAD(self):
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path.startswith("/api/"):
                return self._api("GET")
            return super().do_HEAD()

        def do_POST(self):
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path.startswith("/api/"):
                return self._api("POST")
            self.send_response(405)
            self.end_headers()

    return Handler


def make_server(db_path=None, port=0, env=None):
    db_path = pathlib.Path(db_path) if db_path else (ROOT / "local.db")
    init_db(db_path)
    api = Api(db_path, env=env)
    handler = make_handler(api, PUBLIC)
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    return httpd, httpd.server_address[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8787")))
    ap.add_argument("--db", default=str(ROOT / "local.db"))
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()
    if args.reset and pathlib.Path(args.db).exists():
        pathlib.Path(args.db).unlink()
    httpd, port = make_server(args.db, args.port, env=os.environ)
    print(f"play-games local server: http://127.0.0.1:{port}  (db={args.db})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
