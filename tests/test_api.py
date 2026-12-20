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
        check("scores 컬럼(개인정보 없음)", cols, ["id", "game", "value", "lang", "created_at"])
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
        check_true("sitemap ko/en/privacy 포함", "https://play.1yeol.com/" in locs and "https://play.1yeol.com/en/" in locs and "https://play.1yeol.com/privacy.html" in locs and "https://play.1yeol.com/en/privacy.html" in locs)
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
