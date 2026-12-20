#!/usr/bin/env python3
"""🎮 미니게임 허브 — API 계약 테스트 (local_server.py · SQLite · HTTP 실요청).

실행:
  python3 tests/test_api.py
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import local_server  # noqa: E402

passes = 0
fails: list[str] = []


def check(name, got, want):
    global passes
    if got == want:
        passes += 1
        print(f"  PASS {name}: {got}")
    else:
        fails.append(name)
        print(f"  FAIL {name}: {got} (기대 {want})")


def check_true(name, cond, detail=""):
    global passes
    if cond:
        passes += 1
        print(f"  PASS {name}" + (f" — {detail}" if detail else ""))
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


class Client:
    def __init__(self, base):
        self.base = base

    def req(self, method, path, body=None, raw=None, headers=None):
        url = self.base + path
        data = None
        hdrs = {"Accept": "application/json"}
        if raw is not None:
            data = raw
            hdrs["Content-Type"] = "application/json"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        r = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(r, timeout=15) as resp:
                raw_body = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "json" in ctype:
                    return resp.status, json.loads(raw_body.decode("utf-8"))
                return resp.status, raw_body
        except urllib.error.HTTPError as e:
            raw_body = e.read()
            try:
                return e.code, json.loads(raw_body.decode("utf-8"))
            except Exception:
                return e.code, raw_body

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.req("POST", path, body=body, **kw)


def start(env=None):
    tmp = tempfile.mkdtemp(prefix="play-games-api-")
    db_path = pathlib.Path(tmp) / "test.db"
    httpd, port = local_server.make_server(db_path=db_path, port=0, env=env or {})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, db_path, Client(f"http://127.0.0.1:{port}")


def main():
    httpd, db_path, c = start()
    try:
        print("\n[1. 상태 · 설정]")
        st, d = c.get("/api/health")
        check("health 200", st, 200)
        check("health ok", d.get("ok"), True)
        check("health db", d.get("db"), "ok")

        st, d = c.get("/api/config")
        check("config 200", st, 200)
        check("config ok", d.get("ok"), True)
        check("config adsense client", d["adsense"]["client"], "ca-pub-3132562341790872")
        check("config adsense enabled", d["adsense"]["enabled"], True)
        check("config slots", d["adsense"]["slots"], {"top": "1126050140", "mid": "7499886808", "bottom": "9906044944"})
        check("config games", d["games"], ["reaction", "sequence", "memory"])
        check("config baselineWeight", d["baselineWeight"], 200)
        check("config rateLimit", d["rateLimitPerHour"], 200)

        print("\n[2. 초기 통계 · 백분위]")
        st, d = c.get("/api/stats")
        check("stats 200", st, 200)
        check("stats total 0", d.get("total"), 0)
        for g in ("reaction", "sequence", "memory"):
            check(f"stats {g} count 0", d["stats"][g]["count"], 0)
            check(f"stats {g} avg null", d["stats"][g]["avg"], None)
            check(f"stats {g} best null", d["stats"][g]["best"], None)

        st, d = c.get("/api/stats?game=reaction")
        check("stats?game=reaction 키", list(d["stats"].keys()), ["reaction"])
        st, d = c.get("/api/stats?game=nope")
        check("stats 없는 게임 400", st, 400)
        check("stats 없는 게임 error", d.get("error"), "validation")

        st, d = c.get("/api/percentile?game=reaction&value=273")
        check("percentile 200", st, 200)
        check("percentile 273 ≈ 50", d["percentile"], 50.0)
        check("percentile top", d["top"], 50)
        check("percentile grade", d["grade"], "good")
        check("percentile total 0", d["total"], 0)

        st, d = c.get("/api/percentile?game=reaction&value=abc")
        check("percentile 이상한 값 400", st, 400)
        st, d = c.get("/api/percentile?game=nope&value=100")
        check("percentile 없는 게임 400", st, 400)
        st, d = c.get("/api/percentile?game=memory&value=8")
        check("percentile memory 8 → genius", d["grade"], "genius")
        check_true("percentile memory 8 > 90", d["percentile"] > 90, f"{d['percentile']}")

        print("\n[3. 점수 저장 — 반응속도]")
        st, d = c.post("/api/scores", {"game": "reaction", "value": 240, "lang": "ko"})
        check("첫 저장 201", st, 201)
        check("저장 ok", d.get("ok"), True)
        check("저장 game", d["game"], "reaction")
        check("저장 value", d["value"], 240)
        check("저장 grade", d["grade"], "eagle")
        check("저장 total 1", d["total"], 1)
        check("저장 avg 240", d["avg"], 240)
        check("저장 best 240", d["best"], 240)
        base_240 = local_server.baseline_percentile("reaction", 240)
        exp_p = local_server.round1(local_server.blended_percentile(base_240, 0, 1, 200))
        check("첫 저장 percentile 공식 일치", d["percentile"], exp_p)
        check("첫 저장 top", d["top"], local_server.top_from_percentile(exp_p))

        check("두 번째 저장 300", c.post("/api/scores", {"game": "reaction", "value": 300})[0], 201)
        check("세 번째 저장 180", c.post("/api/scores", {"game": "reaction", "value": 180})[0], 201)

        st, d = c.post("/api/scores", {"game": "reaction", "value": 220})
        check("네 번째 저장 220", st, 201)
        base_220 = local_server.baseline_percentile("reaction", 220)
        exp_p = local_server.round1(local_server.blended_percentile(base_220, 2, 4, 200))
        check("220 percentile: 4명 중 2명(240,300) 이김", d["percentile"], exp_p)
        check("220 total 4", d["total"], 4)
        check("220 avg 235", d["avg"], 235)
        check("220 best 180(최솟값)", d["best"], 180)

        st, d = c.get("/api/stats?game=reaction")
        s = d["stats"]["reaction"]
        check("stats 반응속도 count 4", s["count"], 4)
        check("stats 반응속도 avg 235", s["avg"], 235)
        check("stats 반응속도 best 180", s["best"], 180)
        check("stats 반응속도 todayCount 4", s["todayCount"], 4)
        check("stats total 4", d["total"], 4)

        print("\n[4. 점수 저장 — 1~25 · 기억력]")
        st, d = c.post("/api/scores", {"game": "sequence", "value": 18.426, "lang": "en"})
        check("sequence 201", st, 201)
        check("sequence 2자리 반올림", d["value"], 18.43)
        check("sequence grade great", d["grade"], "great")
        check("sequence total 1", d["total"], 1)
        base_seq = local_server.baseline_percentile("sequence", 18.43)
        check("sequence percentile 공식", d["percentile"], local_server.round1(local_server.blended_percentile(base_seq, 0, 1, 200)))

        st, d = c.post("/api/scores", {"game": "sequence", "value": 12})
        check("sequence 12초 lightning", d["grade"], "lightning")
        check("sequence 12초 best 12", d["best"], 12)
        check("sequence 12초 avg 15.22", d["avg"], 15.22)
        base_12 = local_server.baseline_percentile("sequence", 12)
        check("sequence 12초 beaten 1(18.43)", d["percentile"], local_server.round1(local_server.blended_percentile(base_12, 1, 2, 200)))

        st, d = c.post("/api/scores", {"game": "memory", "value": 5})
        check("memory 5 → 201", st, 201)
        check("memory grade good", d["grade"], "good")
        check("memory total 1", d["total"], 1)
        st, d = c.post("/api/scores", {"game": "memory", "value": 8})
        check("memory 8 → genius", d["grade"], "genius")
        check("memory 8 best 8", d["best"], 8)
        check("memory 8 avg 6.5 → 7 반올림", d["avg"], 7)
        st, d = c.post("/api/scores", {"game": "memory", "value": 3})
        check("memory 3 → growing", d["grade"], "growing")
        base_3 = local_server.baseline_percentile("memory", 3)
        check("memory 3 beaten 0(더 낮은 값 없음)", d["percentile"], local_server.round1(local_server.blended_percentile(base_3, 0, 3, 200)))
        st, d = c.post("/api/scores", {"game": "memory", "value": 0})
        check("memory 0 → start", d["grade"], "start")
        check("memory 0 best 그대로 8", d["best"], 8)
        st, d = c.post("/api/scores", {"game": "memory", "value": 6})
        base_6 = local_server.baseline_percentile("memory", 6)
        check("memory 6 beaten 3(5,3,0)", d["percentile"], local_server.round1(local_server.blended_percentile(base_6, 3, 5, 200)))
        check("memory 6 grade great", d["grade"], "great")

        print("\n[5. 검증 · 오류 처리]")
        bad_cases = [
            ("없는 게임", {"game": "nope", "value": 100}, "validation"),
            ("값 없음", {"game": "reaction"}, "validation"),
            ("문자열 값", {"game": "reaction", "value": "abc"}, "validation"),
            ("범위 밖 reaction", {"game": "reaction", "value": 20}, "validation"),
            ("범위 밖 memory", {"game": "memory", "value": 99}, "validation"),
            ("소수 memory", {"game": "memory", "value": 4.5}, "validation"),
            ("범위 밖 sequence", {"game": "sequence", "value": 0.4}, "validation"),
            ("음수 sequence", {"game": "sequence", "value": -5}, "validation"),
            ("허니팟", {"game": "reaction", "value": 200, "website": "http://spam"}, "spam"),
        ]
        for name, body, want in bad_cases:
            st, d = c.post("/api/scores", body)
            check(f"{name} 400", st, 400)
            check(f"{name} error={want}", d.get("error"), want)
            check(f"{name} ok=false", d.get("ok"), False)

        st, d = c.post("/api/scores", raw=b"{not json")
        check("깨진 JSON 400", st, 400)
        check("깨진 JSON error", d.get("error"), "invalid_json")
        st, d = c.post("/api/scores", raw=b"[1,2,3]")
        check("배열 body 400", st, 400)
        check("배열 body error", d.get("error"), "invalid_json")
        st, d = c.post("/api/scores", raw=b'{"game":"reaction","value":200,"pad":"' + b"x" * 21000 + b'"}')
        check("과대 body 413", st, 413)
        check("과대 body error", d.get("error"), "too_large")

        st, d = c.get("/api/stats?game=reaction")
        check("오류 요청은 저장 안 됨(count 4 유지)", d["stats"]["reaction"]["count"], 4)

        st, d = c.post("/api/stats", {"game": "reaction"})
        check("POST /api/stats 405", st, 405)
        check("POST /api/stats error", d.get("error"), "method_not_allowed")
        st, d = c.get("/api/scores")
        check("GET /api/scores 405", st, 405)
        st, d = c.get("/api/unknown")
        check("없는 API 404", st, 404)
        check("없는 API error", d.get("error"), "not_found")

        st, raw = c.req("OPTIONS", "/api/scores")
        check("OPTIONS /api/scores 204", st, 204)

        print("\n[6. 익명 IP 해시 · 저장 내용]")
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM rate_events")]
        keys = {r["client_key"] for r in rows}
        check_true("rate_events 해시 32자", all(len(k) == 32 and all(ch in "0123456789abcdef" for ch in k) for k in keys))
        check_true("rate_events 에 원문 IP 없음", all("127.0.0.1" not in k for k in keys))
        check_true("rate_events action=score", all(r["action"] == "score" for r in rows))
        check("rate_events 수 = 저장 성공 수 11", len(rows), 11)

        score_rows = [dict(r) for r in conn.execute("SELECT * FROM scores ORDER BY id")]
        check("scores 총 11건", len(score_rows), 11)
        check("scores 순수 숫자", [r["value"] for r in score_rows if r["game"] == "reaction"], [240, 300, 180, 220])
        check("scores lang 저장", [r["lang"] for r in score_rows][:5], ["ko", "ko", "ko", "ko", "en"])
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(scores)")]
        check("scores 컬럼(개인정보 없음 + 선택 nickname)", cols, ["id", "game", "value", "lang", "created_at", "nickname"])
        conn.close()

        print("\n[7. 요청 제한 (IP별 1시간) · IP 헤더 분리]")
        httpd2, _, c2 = start({"RATE_LIMIT_PER_HOUR": "3"})
        try:
            for i in range(3):
                st, d = c2.post("/api/scores", {"game": "reaction", "value": 250 + i}, headers={"CF-Connecting-IP": "203.0.113.10"})
                check(f"제한 내 {i+1}번째 201", st, 201)
            st, d = c2.post("/api/scores", {"game": "reaction", "value": 260}, headers={"CF-Connecting-IP": "203.0.113.10"})
            check("4번째 429", st, 429)
            check("429 error", d.get("error"), "rate_limited")
            check("429 ok false", d.get("ok"), False)
            st, d = c2.post("/api/scores", {"game": "reaction", "value": 260}, headers={"CF-Connecting-IP": "203.0.113.99"})
            check("다른 IP 는 201", st, 201)
            check("다른 IP total 4", d.get("total"), 4)
        finally:
            httpd2.shutdown()
            httpd2.server_close()

        print("\n[8. 정적 파일 서빙]")
        st, raw = c.get("/")
        text = raw.decode("utf-8") if isinstance(raw, bytes) else json.dumps(raw)
        check("GET / 200", st, 200)
        check_true("/ 에 hero 타이틀", "두뇌·반응속도 미니게임 3종" in text)
        check_true("/ 에 광고 슬롯 3개", all(s in text for s in ("1126050140", "7499886808", "9906044944")))
        st, raw = c.get("/en/")
        en_text = raw.decode("utf-8") if isinstance(raw, bytes) else ""
        check("GET /en/ 200", st, 200)
        check_true("/en/ 영어 title", "<title" in en_text and "Mini Game Hub" in en_text)
        check_true("/en/ hreflang ko/en", 'hreflang="ko"' in en_text and 'hreflang="en"' in en_text and 'hreflang="x-default"' in en_text)
        check_true("/en/ canonical", 'href="https://play.1yeol.com/en/"' in en_text)

        for path in ("/style.css", "/app.js", "/i18n.js", "/i18n-data.js", "/privacy.html", "/en/privacy.html", "/ads.txt", "/robots.txt"):
            st, raw = c.get(path)
            check(f"GET {path} 200", st, 200)

        st, raw = c.get("/privacy")
        check("GET /privacy → 200", st, 200)
        st, raw = c.get("/en/privacy")
        check("GET /en/privacy → 200", st, 200)

        st, raw = c.get("/sitemap.xml")
        check("sitemap 200", st, 200)
        root = ET.fromstring(raw.decode("utf-8") if isinstance(raw, bytes) else "")
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9", "xhtml": "http://www.w3.org/1999/xhtml"}
        locs = [e.text for e in root.findall("sm:url/sm:loc", ns)]
        check("sitemap URL 4개", len(locs), 4)
        check_true("sitemap ko/en/privacy 포함", "https://play.1yeol.com/" in locs and "https://play.1yeol.com/en/" in locs and "https://play.1yeol.com/privacy" in locs and "https://play.1yeol.com/en/privacy" in locs)
        alts = root.findall("sm:url[1]/xhtml:link", ns)
        check("sitemap 첫 URL alternate 3개", len(alts), 3)

        st, raw = c.get("/robots.txt")
        robots = raw.decode("utf-8") if isinstance(raw, bytes) else ""
        check_true("robots Sitemap", "Sitemap: https://play.1yeol.com/sitemap.xml" in robots)
        check_true("robots /api 차단", "Disallow: /api/" in robots)

        st, raw = c.get("/ads.txt")
        ads = raw.decode("utf-8") if isinstance(raw, bytes) else ""
        check_true("ads.txt 게시자", "pub-3132562341790872" in ads and "DIRECT" in ads)

        st, raw = c.get("/og-image.png")
        check("og-image 200", st, 200)
        if isinstance(raw, bytes):
            check_true("og-image PNG 시그니처", raw[:8] == b"\x89PNG\r\n\x1a\n")
            check_true("og-image 20KB 이상", len(raw) > 20000, f"{len(raw)} bytes")

        print("\n[9. 퍼센타일 조회 일관성]")
        st, d = c.get("/api/percentile?game=reaction&value=220")
        check("percentile 220 total 4", d["total"], 4)
        # 현재 저장: [240, 300, 180, 220] → 220보다 느린 사람 = 240, 300 = 2명
        exp = local_server.round1(local_server.blended_percentile(base_220, 2, 4, 200))
        check("percentile 220 저장분과 동일", d["percentile"], exp)
        check("percentile 220 grade eagle", d["grade"], "eagle")

        print("\n[10. 실시간 TOP 10 순위표 — 조회 계약]")
        httpd3, db3, c3 = start()
        try:
            st, d = c3.get("/api/config")
            lb_cfg = d.get("leaderboard", {})
            check("config leaderboard limit", lb_cfg.get("limit"), 10)
            check("config leaderboard periods", lb_cfg.get("periods"), ["all", "today"])
            check("config leaderboard rules", lb_cfg.get("rules"), local_server.LEADERBOARD_RULES)
            check("config leaderboard nickname", lb_cfg.get("nickname"), {"min": 2, "max": 12})

            st, d = c3.get("/api/leaderboard?game=reaction")
            check("leaderboard 빈 reaction 200", st, 200)
            check("leaderboard ok", d.get("ok"), True)
            check("leaderboard game", d.get("game"), "reaction")
            check("leaderboard period 기본 all", d.get("period"), "all")
            check("leaderboard order asc", d.get("order"), "asc")
            check("leaderboard lowerBetter", d.get("lowerBetter"), True)
            check("leaderboard limit 10", d.get("limit"), 10)
            check("leaderboard 빈 entries", d.get("entries"), [])
            check("leaderboard 빈 count", d.get("count"), 0)
            check("leaderboard 빈 topScore", d.get("topScore"), None)
            check("leaderboard 빈 tenthScore", d.get("tenthScore"), None)
            check_true("leaderboard updatedAt", isinstance(d.get("updatedAt"), str) and d["updatedAt"].endswith("Z"))
            st, d = c3.get("/api/leaderboard?game=memory&period=today")
            check("leaderboard memory 200", st, 200)
            check("leaderboard memory order desc", d.get("order"), "desc")
            check("leaderboard memory lowerBetter False", d.get("lowerBetter"), False)
            check("leaderboard memory period today", d.get("period"), "today")
            st, d = c3.get("/api/leaderboard?game=numbers")
            check("leaderboard numbers 별칭 → sequence", (st, d.get("game")), (200, "sequence"))
            st, d = c3.get("/api/leaderboard?game=sequence&period=all")
            check("leaderboard sequence", (st, d.get("game")), (200, "sequence"))
            st, d = c3.get("/api/leaderboard?game=nope")
            check("leaderboard 없는 게임 400", st, 400)
            check("leaderboard 없는 게임 error", d.get("error"), "validation")
            st, d = c3.get("/api/leaderboard")
            check("leaderboard game 없음 400", st, 400)
            st, d = c3.get("/api/leaderboard?game=reaction&period=week")
            check("leaderboard 잘못된 period 400", st, 400)
            check("leaderboard 잘못된 period fields", "period" in d.get("fields", {}), True)
            st, d = c3.post("/api/leaderboard", {"game": "reaction"})
            check("POST /api/leaderboard 405", st, 405)

            print("\n[11. 순위표 — 반응속도 12명 · 1위/10위 기준값 · 바깥 순위 응답]")
            vals = [130, 150, 170, 190, 210, 230, 250, 270, 290, 310, 330, 350]
            for i, v in enumerate(vals):
                nick = f"Runner{i+1:02d}"
                st, d = c3.post("/api/scores", {"game": "reaction", "value": v, "nickname": nick})
                check(f"반응속도 {v} 201", st, 201)
                check(f"반응속도 {v} registered", d.get("registered"), True)
                check(f"반응속도 {v} nickname", d.get("nickname"), nick)
                check(f"반응속도 {v} rank {i+1}", d.get("rank"), i + 1)
                check(f"반응속도 {v} eligible", d.get("eligible"), True)
                check(f"반응속도 {v} id", isinstance(d.get("id"), int) and d["id"] > 0, True)
                if i < 10:
                    check(f"반응속도 {v} in_top10", d.get("in_top10"), True)
                    check(f"반응속도 {v} gap_to_1st", d.get("gap_to_1st"), v - 130)
                    check(f"반응속도 {v} gap_to_top10", d.get("gap_to_top10"), None)
                else:
                    check(f"반응속도 {v} not in_top10", d.get("in_top10"), False)
                    check(f"반응속도 {v} gap_to_top10 {v - 310}", d.get("gap_to_top10"), v - 310)
                    check(f"반응속도 {v} gap_to_1st None", d.get("gap_to_1st"), None)
                check(f"반응속도 {v} leaderboardCount {i+1}", d.get("leaderboardCount"), i + 1)
            st, d = c3.get("/api/leaderboard?game=reaction&period=all")
            check("반응속도 TOP 10 길이", len(d["entries"]), 10)
            check("반응속도 점수 오름차순", [e["score"] for e in d["entries"]], vals[:10])
            check("반응속도 rank 1~10", [e["rank"] for e in d["entries"]], list(range(1, 11)))
            check("반응속도 닉네임", [e["nickname"] for e in d["entries"]], [f"Runner{i+1:02d}" for i in range(10)])
            check("반응속도 entries 키", sorted(d["entries"][0].keys()), ["created_at", "nickname", "rank", "score"])
            check_true("반응속도 entries created_at ISO", all(e["created_at"].endswith("Z") for e in d["entries"]))
            check("반응속도 count 12", d["count"], 12)
            check("반응속도 topScore 130", d["topScore"], 130)
            check("반응속도 tenthScore 310", d["tenthScore"], 310)

            print("\n[12. 순위표 — 기억력 내림차순 · 동점 순위 · 1~25 오름차순")
            for val, nick, want_rank, want_gap1 in [(10, "MemA", 1, 0), (8, "MemB", 2, 2), (8, "MemC", 2, 2), (5, "MemD", 4, 5), (1, "MemE", 5, 9)]:
                st, d = c3.post("/api/scores", {"game": "memory", "value": val, "nickname": nick})
                check(f"기억력 {val} 201", st, 201)
                check(f"기억력 {val} rank", d.get("rank"), want_rank)
                check(f"기억력 {val} in_top10", d.get("in_top10"), True)
                check(f"기억력 {val} gap_to_1st", d.get("gap_to_1st"), want_gap1)
            st, d = c3.get("/api/leaderboard?game=memory&period=all")
            check("기억력 점수 내림차순", [e["score"] for e in d["entries"]], [10, 8, 8, 5, 1])
            check("기억력 동점 순위 [1,2,2,4,5]", [e["rank"] for e in d["entries"]], [1, 2, 2, 4, 5])
            check("기억력 count 5", d["count"], 5)
            check("기억력 topScore 10", d["topScore"], 10)
            check("기억력 10명 미만 tenthScore None", d["tenthScore"], None)

            st, d = c3.post("/api/scores", {"game": "sequence", "value": 2.99, "nickname": "TooFast"})
            check("1~25 2.99초 201(통계 저장)", st, 201)
            check("1~25 2.99초 eligible False", d.get("eligible"), False)
            check("1~25 2.99초 registered False", d.get("registered"), False)
            check("1~25 2.99초 nickname None", d.get("nickname"), None)
            check("1~25 2.99초 reason", d.get("reason"), "not_eligible")
            check("1~25 2.99초 rank None", d.get("rank"), None)
            check("1~25 2.99초 gap 없음", (d.get("gap_to_top10"), d.get("gap_to_1st")), (None, None))
            st, d = c3.post("/api/scores", {"game": "sequence", "value": 3.0, "nickname": "SeqA"})
            check("1~25 3.0초 경계 registered", (st, d.get("registered"), d.get("rank")), (201, True, 1))
            st, d = c3.post("/api/scores", {"game": "sequence", "value": 3.01, "nickname": "SeqB"})
            check("1~25 3.01초 rank 2", (st, d.get("rank")), (201, 2))
            check("1~25 3.01초 gap_to_1st 0.01", d.get("gap_to_1st"), 0.01)
            st, d = c3.get("/api/leaderboard?game=sequence&period=all")
            check("1~25 TOP(별칭 numbers 동일)", [e["nickname"] for e in d["entries"]], ["SeqA", "SeqB"])
            check("1~25 scores", [e["score"] for e in d["entries"]], [3.0, 3.01])
            check("1~25 count 2 (2.99초 제외)", d["count"], 2)
            st, d = c3.get("/api/leaderboard?game=numbers&period=all")
            check("numbers 별칭 entries", [e["nickname"] for e in d["entries"]], ["SeqA", "SeqB"])

            print("\n[13. 순위표 — 매크로/비정상 차단 경계 · 서버 필터")
            for game, val, nick, want_elig in [
                ("reaction", 99, "Fast99", False), ("reaction", 100, "Fast100", True),
                ("memory", 26, "High26", False), ("memory", 25, "Mem25", True), ("memory", 0, "Zero0", False),
            ]:
                st, d = c3.post("/api/scores", {"game": game, "value": val, "nickname": nick})
                check(f"경계 {game} {val} 201", st, 201)
                check(f"경계 {game} {val} eligible", d.get("eligible"), want_elig)
                check(f"경계 {game} {val} registered", d.get("registered"), want_elig)
                if not want_elig:
                    check(f"경계 {game} {val} reason", d.get("reason"), "not_eligible")
                    check(f"경계 {game} {val} nickname None", d.get("nickname"), None)
            st, d = c3.get("/api/leaderboard?game=reaction&period=all")
            check("반응속도 100ms 등재", d["entries"][0], {"rank": 1, "nickname": "Fast100", "score": 100, "created_at": d["entries"][0]["created_at"]})
            check("반응속도 99ms 미등재", [e["nickname"] for e in d["entries"] if e["score"] == 99], [])
            check("반응속도 count 13 (100 포함)", d["count"], 13)
            check("반응속도 topScore 100", d["topScore"], 100)
            check("반응속도 tenthScore 290", d["tenthScore"], 290)
            st, d = c3.get("/api/leaderboard?game=memory&period=all")
            check("기억력 25 등재 · 26/0 미등재", [e["nickname"] for e in d["entries"]][:2], ["Mem25", "MemA"])
            check("기억력 count 6", d["count"], 6)
            # DB에 직접 넣은 기준 미달 nickname 행도 조회에서 제외 (방어적 필터)
            conn3 = sqlite3.connect(str(db3))
            conn3.execute("INSERT INTO scores (game, value, lang, created_at, nickname) VALUES ('reaction', 80, 'ko', ?, 'Cheater')", (local_server.utc_now(),))
            conn3.execute("INSERT INTO scores (game, value, lang, created_at, nickname) VALUES ('memory', 30, 'ko', ?, 'CheatMem')", (local_server.utc_now(),))
            conn3.commit()
            conn3.close()
            st, d = c3.get("/api/leaderboard?game=reaction&period=all")
            check("DB 직접 주입 80ms 제외", [e for e in d["entries"] if e["nickname"] == "Cheater"], [])
            check("반응속도 count 13 유지", d["count"], 13)
            st, d = c3.get("/api/leaderboard?game=memory&period=all")
            check("DB 직접 주입 레벨30 제외", [e for e in d["entries"] if e["nickname"] == "CheatMem"], [])
            check("기억력 count 6 유지", d["count"], 6)

            print("\n[14. 순위표 — 오늘(KST 00:00 이후) 필터")
            from datetime import datetime as _dt, timedelta as _td
            start_iso = local_server.kst_day_start_iso()
            start_dt = _dt.strptime(start_iso, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=__import__("datetime").timezone.utc)
            before_iso = (start_dt - _td(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            conn3 = sqlite3.connect(str(db3))
            conn3.execute("UPDATE scores SET created_at = ? WHERE nickname = 'Runner01'", (before_iso,))
            conn3.execute("UPDATE scores SET created_at = ? WHERE nickname = 'Runner02'", (start_iso,))
            conn3.execute("UPDATE scores SET created_at = ? WHERE nickname = 'MemA'", (before_iso,))
            conn3.commit()
            conn3.close()
            st, d = c3.get("/api/leaderboard?game=reaction&period=today")
            names_today = [e["nickname"] for e in d["entries"]]
            check("오늘 top10 10명", len(d["entries"]), 10)
            check("오늘 Runner01(어제) 제외", "Runner01" in names_today, False)
            check("오늘 Runner02(자정 경계) 포함", "Runner02" in names_today, True)
            check("오늘 count 12", d["count"], 12)
            check("오늘 topScore 100", d["topScore"], 100)
            check("오늘 tenthScore 310", d["tenthScore"], 310)
            st, d = c3.get("/api/leaderboard?game=reaction&period=all")
            check("전체 count 13 유지", d["count"], 13)
            check("전체 top10에 Runner01 포함", d["entries"][1]["nickname"], "Runner01")
            check("전체 tenthScore 290", d["tenthScore"], 290)
            st, d = c3.get("/api/leaderboard?game=memory&period=today")
            check("기억력 오늘 MemA 제외", [e["nickname"] for e in d["entries"]], ["Mem25", "MemB", "MemC", "MemD", "MemE"])
            check("기억력 오늘 count 5", d["count"], 5)
            check("기억력 오늘 topScore 25", d["topScore"], 25)

            print("\n[15. 점수 응답 rank · gap_to_top10 · gap_to_1st (익명 저장 유지)")
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 200})
            check("익명 200ms 201", st, 201)
            check("익명 registered False", d.get("registered"), False)
            check("익명 nickname None", d.get("nickname"), None)
            check("익명 200ms rank 6", d.get("rank"), 6)
            check("익명 200ms in_top10", d.get("in_top10"), True)
            check("익명 200ms gap_to_1st 100", d.get("gap_to_1st"), 100)
            check("익명 200ms gap_to_top10 None", d.get("gap_to_top10"), None)
            check("익명 200ms leaderboardCount 13", d.get("leaderboardCount"), 13)
            check("익명 200ms topScore", (d.get("topScore"), d.get("tenthScore")), (100, 290))
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 400})
            check("익명 400ms 201", st, 201)
            check("익명 400ms rank 14", d.get("rank"), 14)
            check("익명 400ms in_top10 False", d.get("in_top10"), False)
            check("익명 400ms gap_to_top10 110", d.get("gap_to_top10"), 110)
            check("익명 400ms gap_to_1st None", d.get("gap_to_1st"), None)
            st, d = c3.post("/api/scores", {"game": "sequence", "value": 2.5})
            check("익명 1~25 2.5초 ineligible", (st, d.get("eligible"), d.get("rank"), d.get("gap_to_top10")), (201, False, None, None))
            st, d = c3.post("/api/scores", {"game": "memory", "value": 8})
            check("익명 기억력 8 rank 3 (25,10)", (st, d.get("rank"), d.get("in_top10")), (201, 3, True))
            check("익명 기억력 8 gap_to_1st 17", d.get("gap_to_1st"), 17)

            print("\n[16. 닉네임 등록 모드(scoreId · 한 판당 1회 · 검증)")
            st_before = c3.get("/api/stats")[1]["total"]
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 220})
            check("등록 대상 익명 220ms 201", st, 201)
            sid = d.get("id")
            check("등록 대상 id", isinstance(sid, int), True)
            check("등록 전 rank 7 (100,130,150,170,190,210)", (d.get("rank"), d.get("gap_to_1st")), (7, 120))
            st, d = c3.post("/api/scores", {"scoreId": sid, "nickname": "  등록왕  "})
            check("등록 200", st, 200)
            check("등록 registered", d.get("registered"), True)
            check("등록 nickname 앞뒤 공백 제거", d.get("nickname"), "등록왕")
            check("등록 id 동일", d.get("id"), sid)
            check("등록 rank 7", d.get("rank"), 7)
            check("등록 gap_to_1st 120", d.get("gap_to_1st"), 120)
            check("등록 message", d.get("message"), "순위표에 등록했어요.")
            st_after = c3.get("/api/stats")[1]["total"]
            check("등록은 통계 행 추가 없음 (+1은 직전 익명 220ms 1행)", st_after, st_before + 1)
            st, d = c3.get("/api/leaderboard?game=reaction&period=all")
            check("등록 후 순위표 반영", [e["nickname"] for e in d["entries"]][6], "등록왕")
            check("등록 후 count 14", d["count"], 14)
            st, d = c3.post("/api/scores", {"scoreId": sid, "nickname": "두번째"})
            check("같은 기록 재등록 409", st, 409)
            check("재등록 error", d.get("error"), "already_registered")
            st, d = c3.post("/api/scores", {"scoreId": 999999, "nickname": "없는기록"})
            check("없는 기록 404", (st, d.get("error")), (404, "not_found"))
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 230})
            sid2 = d["id"]
            st, d = c3.post("/api/scores", {"scoreId": sid2, "nickname": "<script>"})
            check("등록 닉네임 태그 400", (st, d.get("error"), d.get("reason")), (400, "validation", "chars"))
            st, d = c3.post("/api/scores", {"scoreId": sid2, "nickname": "Honey", "website": "http://spam"})
            check("등록 허니팟 400 spam", (st, d.get("error")), (400, "spam"))
            conn3 = sqlite3.connect(str(db3))
            row = conn3.execute("SELECT nickname FROM scores WHERE id = ?", (sid2,)).fetchone()
            conn3.close()
            check("실패한 등록은 nickname NULL 유지", row[0], None)
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 99})
            sid3 = d["id"]
            st, d = c3.post("/api/scores", {"scoreId": sid3, "nickname": "LateReg"})
            check("기준 미달 기록 등록 400", (st, d.get("error")), (400, "not_eligible"))
            check("기준 미달 등록 rule", d.get("rule"), {"min": 100, "max": None})
            st, d = c3.post("/api/scores", {"scoreId": "abc", "nickname": "BadId"})
            check("잘못된 scoreId 400", (st, d.get("error")), (400, "validation"))
            # 직접 제출 닉네임 검증
            for name, body, want_reason in [
                ("너무 짧음", {"game": "reaction", "value": 240, "nickname": "A"}, "length"),
                ("비속어", {"game": "reaction", "value": 240, "nickname": "시발"}, "profanity"),
                ("스크립트 태그", {"game": "reaction", "value": 240, "nickname": "<b>x</b>"}, "chars"),
                ("13자", {"game": "reaction", "value": 240, "nickname": "가나다라마바사아자차카타파"}, "length"),
                ("숫자형", {"game": "reaction", "value": 240, "nickname": 123}, "required"),
            ]:
                st, d = c3.post("/api/scores", body)
                check(f"닉네임 {name} 400", st, 400)
                check(f"닉네임 {name} reason", d.get("reason"), want_reason)
                check_true(f"닉네임 {name} fields.nickname", "nickname" in d.get("fields", {}))
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 240, "nickname": "   "})
            check("빈 닉네임은 익명 저장 201", (st, d.get("registered"), d.get("nickname")), (201, False, None))
            st, d = c3.post("/api/scores", {"game": "reaction", "value": 240, "nickname": "  SpaceMan  "})
            check("직접 제출 닉네임 정규화", (st, d.get("registered"), d.get("nickname")), (201, True, "SpaceMan"))
            # DB 상태 확인 — XSS/원치 않는 문자 없음, rate_events action=leaderboard 존재
            conn3 = sqlite3.connect(str(db3))
            nicks = [r[0] for r in conn3.execute("SELECT nickname FROM scores WHERE nickname IS NOT NULL")]
            check_true("저장된 모든 닉네임 안전 문자", all(all(local_server.is_allowed_nickname_char(c) for c in n) for n in nicks))
            check_true("저장된 닉네임 12자 이하", all(2 <= len(n) <= 12 for n in nicks))
            ev = conn3.execute("SELECT COUNT(*) FROM rate_events WHERE action = 'leaderboard'").fetchone()[0]
            conn3.close()
            check_true("rate_events action=leaderboard 기록", ev >= 1, ev)
        finally:
            httpd3.shutdown()
            httpd3.server_close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    if fails:
        print(f"\n❌ FAIL {len(fails)}건 / PASS {passes}건")
        for f in fails:
            print("  -", f)
        sys.exit(1)
    print(f"\n✅ 전체 {passes}건 통과")


if __name__ == "__main__":
    main()
