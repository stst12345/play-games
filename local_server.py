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

# ── 실시간 TOP 10 순위표 규칙 (functions/api/[[path]].js 와 동일) ──
LEADERBOARD_LIMIT = 10
LEADERBOARD_ALIASES = {"numbers": "sequence"}
LEADERBOARD_RULES = {
    "reaction": {"min": 100, "max": None},   # 100ms 이상만 등재 (매크로·비정상 차단)
    "sequence": {"min": 3.0, "max": None},   # 3.0초 이상만 등재
    "memory": {"min": 1, "max": 25},         # 레벨 1~25 만 등재
}
NICKNAME_MIN = 2
NICKNAME_MAX = 12
NICKNAME_PROFANITY = [
    "시발", "씨발", "씨팔", "시팔", "개새끼", "새끼", "병신", "지랄", "좆", "좆같", "엿먹",
    "미친놈", "미친년", "개년", "개놈", "니미", "엠창", "창녀", "걸레", "똥개", "꺼져",
    "죽어라", "ㅅㅂ", "ㅂㅅ", "ㅈㄴ", "야동", "섹스", "자위", "강간", "성폭행",
    "fuck", "shit", "bitch", "asshole", "bastard", "cunt", "dick", "cock", "pussy",
    "whore", "slut", "nigger", "nigga", "faggot", "porn", "penis", "vagina", "boobs", "motherf",
]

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


# ───────────────────────────── 순위표 · 닉네임 규칙 ─────────────────────────────

def leaderboard_game(raw):
    """game 파라미터 정규화 — 기존 키(reaction·sequence·memory) + 별칭 numbers→sequence."""
    g = raw.strip().lower() if isinstance(raw, str) else ""
    if g in LEADERBOARD_ALIASES:
        return LEADERBOARD_ALIASES[g]
    return g if g in GAME_KEYS else None


def escape_html(s):
    return (str("" if s is None else s)
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def normalize_nickname(raw):
    if not isinstance(raw, str):
        return ""
    return re.sub(r"\s+", " ", raw).strip()


def is_allowed_nickname_char(ch):
    cp = ord(ch)
    if 0xAC00 <= cp <= 0xD7A3 or 0x3131 <= cp <= 0x318E or 0x1100 <= cp <= 0x11FF:
        return True  # 한글 음절 · 호환 자모 · 자모
    if 65 <= cp <= 90 or 97 <= cp <= 122 or 48 <= cp <= 57:
        return True  # 영문 · 숫자
    return cp in (32, 95, 45)  # 공백 _ -


def validate_nickname(raw):
    if not isinstance(raw, str):
        return {"code": "validation", "field": "nickname", "reason": "required", "message": "닉네임을 입력해 주세요."}
    nick = normalize_nickname(raw)
    if not nick:
        return {"code": "validation", "field": "nickname", "reason": "required", "message": "닉네임을 입력해 주세요."}
    if len(nick) < NICKNAME_MIN or len(nick) > NICKNAME_MAX:
        return {"code": "validation", "field": "nickname", "reason": "length", "message": "닉네임은 2~12자로 입력해 주세요."}
    for ch in nick:
        if not is_allowed_nickname_char(ch):
            return {"code": "validation", "field": "nickname", "reason": "chars", "message": "닉네임에는 한글, 영문, 숫자, 공백, _, - 만 사용할 수 있어요."}
    compact = re.sub(r"[\s_-]+", "", nick.lower())
    for term in NICKNAME_PROFANITY:
        if term in compact:
            return {"code": "validation", "field": "nickname", "reason": "profanity", "message": "닉네임에 사용할 수 없는 단어가 들어 있어요."}
    return {"code": "ok", "data": {"nickname": escape_html(nick)}}


def is_leaderboard_eligible(game, value):
    rule = LEADERBOARD_RULES.get(game)
    if not rule:
        return False
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(v):
        return False
    if rule["min"] is not None and v < rule["min"]:
        return False
    if rule["max"] is not None and v > rule["max"]:
        return False
    return True


def clean_value(game, value):
    decimals = GAMES[game]["decimals"]
    v = round_to(float(value), decimals)
    return int(v) if decimals == 0 else v


def eligible_clause(game):
    rule = LEADERBOARD_RULES[game]
    if rule["max"] is not None:
        return "value >= ? AND value <= ?", [rule["min"], rule["max"]]
    return "value >= ?", [rule["min"]]


def leaderboard_scope(game, period):
    clause, rule_params = eligible_clause(game)
    sql = f"game = ? AND nickname IS NOT NULL AND {clause}"
    out = [game] + list(rule_params)
    if period == "today":
        sql += " AND created_at >= ?"
        out.append(kst_day_start_iso())
    return sql, out


def leaderboard_payload(conn, game, period):
    g = GAMES[game]
    order = "ASC" if g["lowerBetter"] else "DESC"
    where, params = leaderboard_scope(game, period)
    rows = db_all(
        conn,
        f"SELECT id, nickname, value, created_at FROM scores WHERE {where} ORDER BY value {order}, created_at ASC, id ASC LIMIT {LEADERBOARD_LIMIT}",
        params,
    )
    cnt = db_first(conn, f"SELECT COUNT(*) AS n FROM scores WHERE {where}", params)
    count = int(cnt["n"] or 0) if cnt else 0
    entries = []
    prev_val = None
    prev_rank = 0
    for i, row in enumerate(rows[:LEADERBOARD_LIMIT]):
        val = clean_value(game, row["value"])
        rank = prev_rank if (i > 0 and val == prev_val) else i + 1
        prev_val, prev_rank = val, rank
        entries.append({"rank": rank, "nickname": str(row["nickname"]), "score": val, "created_at": str(row["created_at"])})
    return {
        "ok": True,
        "game": game,
        "period": period,
        "order": "asc" if g["lowerBetter"] else "desc",
        "lowerBetter": bool(g["lowerBetter"]),
        "limit": LEADERBOARD_LIMIT,
        "entries": entries,
        "count": count,
        "topScore": entries[0]["score"] if entries else None,
        "tenthScore": entries[LEADERBOARD_LIMIT - 1]["score"] if len(entries) >= LEADERBOARD_LIMIT else None,
        "updatedAt": utc_now(),
    }


def rank_info(conn, game, value):
    """전체(all) 랭킹 기준 내 기록의 순위와 격차 — 등재 기준 미달이면 rank=None."""
    g = GAMES[game]
    eligible = is_leaderboard_eligible(game, value)
    where, params = leaderboard_scope(game, "all")
    order = "ASC" if g["lowerBetter"] else "DESC"
    cmp_op = "<" if g["lowerBetter"] else ">"
    cnt = db_first(conn, f"SELECT COUNT(*) AS n FROM scores WHERE {where}", params)
    count = int(cnt["n"] or 0) if cnt else 0
    top_row = db_first(conn, f"SELECT value FROM scores WHERE {where} ORDER BY value {order}, created_at ASC, id ASC LIMIT 1", params)
    tenth_row = db_first(conn, f"SELECT value FROM scores WHERE {where} ORDER BY value {order}, created_at ASC, id ASC LIMIT 1 OFFSET {LEADERBOARD_LIMIT - 1}", params)
    top_score = clean_value(game, top_row["value"]) if top_row else None
    tenth_score = clean_value(game, tenth_row["value"]) if tenth_row else None
    info = {
        "eligible": bool(eligible), "rank": None, "in_top10": False,
        "gap_to_top10": None, "gap_to_1st": None,
        "leaderboardCount": count, "topScore": top_score, "tenthScore": tenth_score,
    }
    if not eligible:
        return info
    better = db_first(conn, f"SELECT COUNT(*) AS n FROM scores WHERE {where} AND value {cmp_op} ?", params + [value])
    rank = 1 + (int(better["n"] or 0) if better else 0)
    v = clean_value(game, value)
    info["rank"] = rank
    info["in_top10"] = rank <= LEADERBOARD_LIMIT
    if info["in_top10"]:
        if top_score is None:
            info["gap_to_1st"] = 0
        else:
            gap = (v - top_score) if g["lowerBetter"] else (top_score - v)
            info["gap_to_1st"] = clean_value(game, max(0.0, gap))
    elif tenth_score is not None:
        gap = (v - tenth_score) if g["lowerBetter"] else (tenth_score - v)
        info["gap_to_top10"] = clean_value(game, max(0.0, gap))
    return info


def score_payload(conn, game, value, score_id, registered, nickname, not_eligible_reason=None):
    p = percentile_for(conn, game, value)
    s = game_stats(conn, game)
    info = rank_info(conn, game, value)
    value = clean_value(game, value)
    data = {
        "ok": True,
        "id": score_id,
        "game": game,
        "value": value,
        "percentile": p["percentile"],
        "top": top_from_percentile(p["percentile"]),
        "grade": grade_for(game, value),
        "total": s["count"],
        "avg": s["avg"],
        "best": s["best"],
        "eligible": info["eligible"],
        "registered": bool(registered),
        "nickname": nickname if registered else None,
        "rank": info["rank"],
        "in_top10": info["in_top10"],
        "gap_to_top10": info["gap_to_top10"],
        "gap_to_1st": info["gap_to_1st"],
        "leaderboardCount": info["leaderboardCount"],
        "topScore": info["topScore"],
        "tenthScore": info["tenthScore"],
        "message": "순위표에 등록했어요." if registered else ("순위표 등재 기준에 미달해 통계에만 저장했어요." if not_eligible_reason else "기록을 저장했어요."),
    }
    if not_eligible_reason:
        data["reason"] = "not_eligible"
    return data


# ───────────────────────────── DB ─────────────────────────────

def connect(db_path):
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        # 기존 DB 호환 마이그레이션: nickname 컬럼이 없으면 먼저 추가한 뒤 스키마(부분 인덱스 포함)를 적용한다.
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "scores" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(scores)")}
            if "nickname" not in cols:
                conn.execute("ALTER TABLE scores ADD COLUMN nickname TEXT")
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
                "leaderboard": {
                    "limit": LEADERBOARD_LIMIT,
                    "periods": ["all", "today"],
                    "rules": LEADERBOARD_RULES,
                    "nickname": {"min": NICKNAME_MIN, "max": NICKNAME_MAX},
                },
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
        if path == "/api/leaderboard":
            if method != "GET":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            raw_game = (query.get("game") or [""])[0]
            game = leaderboard_game(raw_game)
            if not game:
                return self.err(400, "validation", "게임 종류가 올바르지 않아요.", {"fields": {"game": "게임 종류가 올바르지 않아요."}})
            period = ((query.get("period") or [""])[0] or "all").strip().lower()
            if period not in ("all", "today"):
                return self.err(400, "validation", "기간은 all 또는 today 만 가능해요.", {"fields": {"period": "기간은 all 또는 today 만 가능해요."}})
            conn = connect(self.db_path)
            try:
                payload = leaderboard_payload(conn, game, period)
            finally:
                conn.close()
            return 200, payload
        if path == "/api/scores":
            if method != "POST":
                return self.err(405, "method_not_allowed", "허용되지 않는 요청 방식이에요.")
            if not isinstance(body, dict):
                return self.err(400, "invalid_json", "요청 형식이 올바르지 않아요.")
            if isinstance(body.get("website"), str) and body.get("website").strip():
                return self.err(400, "spam", "요청을 처리할 수 없어요.")
            key = hashlib.sha256(f"{client_ip or 'local'}|play-scores-v1".encode()).hexdigest()[:32]
            limit = self._limit()

            # ── 닉네임 등록 모드: 이미 저장된 익명 기록 1건에 닉네임을 붙인다 (한 판당 1회) ──
            score_id_raw = body.get("scoreId", body.get("id"))
            has_score_id = score_id_raw is not None and not isinstance(score_id_raw, bool) and score_id_raw != ""
            if has_score_id:
                try:
                    if isinstance(score_id_raw, bool):
                        raise ValueError
                    if isinstance(score_id_raw, float) and not score_id_raw.is_integer():
                        raise ValueError
                    score_id = int(score_id_raw)
                    if score_id <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    return self.err(400, "validation", "기록 번호가 올바르지 않아요.", {"fields": {"scoreId": "기록 번호가 올바르지 않아요."}})
                nick = validate_nickname(body.get("nickname"))
                if nick["code"] != "ok":
                    return self.err(400, "validation", nick["message"], {"reason": nick["reason"], "fields": {"nickname": nick["message"]}})
                nickname = nick["data"]["nickname"]
                with _db_lock:
                    conn = connect(self.db_path)
                    try:
                        row = db_first(conn, "SELECT id, game, value, lang, nickname, created_at FROM scores WHERE id = ?", (score_id,))
                        if not row:
                            return self.err(404, "not_found", "기록을 찾을 수 없어요.")
                        if row["nickname"] is not None:
                            return self.err(409, "already_registered", "이미 순위표에 등록한 기록이에요.")
                        game = str(row["game"])
                        if game not in GAME_KEYS:
                            return self.err(400, "validation", "게임 종류가 올바르지 않아요.")
                        value = clean_value(game, row["value"])
                        if not is_leaderboard_eligible(game, value):
                            return self.err(400, "not_eligible", "이 기록은 순위표 등재 기준에 미달해 올릴 수 없어요.", {"eligible": False, "game": game, "value": value, "rule": LEADERBOARD_RULES[game]})
                        recent = db_first(
                            conn,
                            "SELECT COUNT(*) AS n FROM rate_events WHERE client_key = ? AND action = 'leaderboard' AND created_at >= ?",
                            (key, utc_iso_before(3600)),
                        )
                        if int(recent["n"] or 0) >= limit:
                            return self.err(429, "rate_limited", "등록 요청이 너무 많아요. 잠시 후 다시 시도해 주세요.")
                        now = utc_now()
                        conn.execute("INSERT INTO rate_events (client_key, action, created_at) VALUES (?, 'leaderboard', ?)", (key, now))
                        conn.execute("UPDATE scores SET nickname = ? WHERE id = ? AND nickname IS NULL", (nickname, score_id))
                        conn.commit()
                        payload = score_payload(conn, game, value, score_id, True, nickname)
                    finally:
                        conn.close()
                return 200, payload

            # ── 점수 저장 모드 (기존 익명 통계 저장 유지 + 선택 닉네임) ──
            validated = validate_score(body)
            if validated["code"] != "ok":
                return self.err(400, "validation", validated["message"], {"fields": {validated.get("field", "value"): validated["message"]}})
            game, value, lang = validated["data"]["game"], validated["data"]["value"], validated["data"]["lang"]
            nickname_to_store = None
            nickname_requested = False
            raw_nick = body.get("nickname")
            if raw_nick is not None and not (isinstance(raw_nick, str) and normalize_nickname(raw_nick) == ""):
                nickname_requested = True
                nick = validate_nickname(raw_nick)
                if nick["code"] != "ok":
                    return self.err(400, "validation", nick["message"], {"reason": nick["reason"], "fields": {"nickname": nick["message"]}})
                if is_leaderboard_eligible(game, value):
                    nickname_to_store = nick["data"]["nickname"]
            with _db_lock:
                conn = connect(self.db_path)
                try:
                    recent = db_first(
                        conn,
                        "SELECT COUNT(*) AS n FROM rate_events WHERE client_key = ? AND action = 'score' AND created_at >= ?",
                        (key, utc_iso_before(3600)),
                    )
                    if int(recent["n"] or 0) >= limit:
                        return self.err(429, "rate_limited", "기록이 너무 많아요. 잠시 후 다시 시도해 주세요.")
                    now = utc_now()
                    conn.execute("INSERT INTO rate_events (client_key, action, created_at) VALUES (?, 'score', ?)", (key, now))
                    cur = conn.execute(
                        "INSERT INTO scores (game, value, lang, created_at, nickname) VALUES (?, ?, ?, ?, ?)",
                        (game, value, lang, now, nickname_to_store),
                    )
                    new_id = cur.lastrowid
                    conn.commit()
                    payload = score_payload(conn, game, value, new_id, nickname_to_store is not None, nickname_to_store,
                                            "not_eligible" if (nickname_requested and nickname_to_store is None) else None)
                finally:
                    conn.close()
            return 201, payload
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
