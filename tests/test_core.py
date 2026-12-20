#!/usr/bin/env python3
"""🎮 미니게임 허브 — 순수 로직 단위 테스트 (QuickJS + Python 패리티).

실행:
  python3 tests/test_core.py

검증 범위:
  - app.js / i18n.js / i18n-data.js / functions/api/[[path]].js 문법
  - PlayCore: 기준 백분위·혼합 백분위·등급·점수 검증·보드 생성·레벨 규칙·공유 링크
  - Functions API 헬퍼(JS) ↔ local_server.py(Python) 동일 결과 패리티
  - 정적 상수/라우트 패리티
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import quickjs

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


def check_close(name, got, want, tol=1e-6):
    global passes
    try:
        ok = abs(float(got) - float(want)) <= tol
    except Exception:
        ok = False
    if ok:
        passes += 1
        print(f"  PASS {name}: {got}")
    else:
        fails.append(name)
        print(f"  FAIL {name}: {got} (기대 {want} ±{tol})")


def jsval(ctx, expr):
    return ctx.eval(f"JSON.stringify({expr})")


def pj(s):
    return json.loads(s)


def build_play_ctx():
    """app.js 를 최소 DOM 스텁과 함께 QuickJS 에서 실행해 window.PlayCore 를 얻는다."""
    app_src = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
    ctx = quickjs.Context()
    ctx.eval("""
      var window = {};
      var document = { readyState: 'loading', addEventListener: function(){} };
      var navigator = {};
      window.PlayI18N = {
        getLang: function(){ return (window.__testLang || 'ko'); },
        t: function(k, vars){
          if (k === 'unit.sec') return (window.__testLang === 'en') ? 's' : '초';
          if (k === 'unit.levelValue') return ((window.__testLang === 'en') ? 'Level ' : '레벨 ') + (vars ? vars.n : '');
          return k;
        }
      };
    """)
    ctx.eval(app_src)
    return ctx


def main():
    app_src = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
    i18n_src = (ROOT / "public" / "i18n.js").read_text(encoding="utf-8")
    data_src = (ROOT / "public" / "i18n-data.js").read_text(encoding="utf-8")
    api_src = (ROOT / "functions/api/[[path]].js").read_text(encoding="utf-8")
    py_src = (ROOT / "local_server.py").read_text(encoding="utf-8")
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    wrangler = (ROOT / "wrangler.toml").read_text(encoding="utf-8")
    html_ko = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
    html_en = (ROOT / "public" / "en" / "index.html").read_text(encoding="utf-8")

    print("\n[1. JS 문법 검사 — QuickJS]")
    for name, src in [
        ("app.js", app_src),
        ("i18n.js", i18n_src),
        ("i18n-data.js", data_src),
        ("functions/api/[[path]].js", re.sub(r"^export\s+", "", api_src, flags=re.M)),
    ]:
        ctx = quickjs.Context()
        ctx.eval("var window = {}; var document = { readyState: 'loading', addEventListener: function(){}, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }, documentElement: { setAttribute: function(){} } }; var location = { pathname: '/', search: '' }; var history = { pushState: function(){}, replaceState: function(){} }; var navigator = { language: 'ko-KR', languages: ['ko-KR'] }; var CustomEvent = function(){}; var localStorage = { getItem: function(){ return null; }, setItem: function(){} };")
        ctx.eval("window = window; window.PlayI18N = null;")
        if name == "app.js":
            src = "(function(){ var window = globalThis.window; });" + src
        try:
            ctx.eval(src)
            check_true(f"{name} 문법", True)
        except Exception as e:  # pragma: no cover
            check_true(f"{name} 문법", False, str(e))

    print("\n[2. PlayCore — 통계 함수]")
    ctx = build_play_ctx()
    ctx.eval("var C = window.PlayCore;")
    check_close("normalCdf(0)", ctx.eval("C.normalCdf(0)"), 0.5, 1e-6)
    check_close("normalCdf(1.96)", ctx.eval("C.normalCdf(1.96)"), 0.975, 1e-3)
    check_close("normalCdf(-1.96)", ctx.eval("C.normalCdf(-1.96)"), 0.025, 1e-3)

    check_close("반응속도 273ms 기준 50%", ctx.eval("C.baselinePercentile('reaction', 273)"), 50, 0.6)
    check_true("반응속도 200ms > 90%", ctx.eval("C.baselinePercentile('reaction', 200)") > 90)
    check_true("반응속도 400ms < 15%", ctx.eval("C.baselinePercentile('reaction', 400)") < 15)
    check_true("반응속도 단조 감소", ctx.eval("C.baselinePercentile('reaction', 150) > C.baselinePercentile('reaction', 250) && C.baselinePercentile('reaction', 250) > C.baselinePercentile('reaction', 350)"))

    check_close("1~25 25초 기준 50%", ctx.eval("C.baselinePercentile('sequence', 25)"), 50, 0.6)
    check_true("1~25 15초 > 85%", ctx.eval("C.baselinePercentile('sequence', 15)") > 85)
    check_true("1~25 60초 < 10%", ctx.eval("C.baselinePercentile('sequence', 60)") < 10)
    check_true("1~25 단조 감소", ctx.eval("C.baselinePercentile('sequence', 10) > C.baselinePercentile('sequence', 25) && C.baselinePercentile('sequence', 25) > C.baselinePercentile('sequence', 40)"))

    check_close("기억력 레벨5 기준 50%", ctx.eval("C.baselinePercentile('memory', 5)"), 50, 0.6)
    check_true("기억력 레벨3 < 25%", ctx.eval("C.baselinePercentile('memory', 3)") < 25)
    check_true("기억력 레벨8 > 90%", ctx.eval("C.baselinePercentile('memory', 8)") > 90)
    check_true("기억력 단조 증가", ctx.eval("C.baselinePercentile('memory', 2) < C.baselinePercentile('memory', 5) && C.baselinePercentile('memory', 5) < C.baselinePercentile('memory', 7)"))
    check_true("백분위 0.5~99.5 클램프", ctx.eval("C.baselinePercentile('reaction', 1) >= 0.5 && C.baselinePercentile('reaction', 1) <= 99.5"))
    check_close("알 수 없는 게임 50", ctx.eval("C.baselinePercentile('nope', 100)"), 50, 1e-9)

    check_close("혼합: 저장 0명이면 기준값", ctx.eval("C.blendedPercentile(50, 0, 0)"), 50, 1e-9)
    check_close("혼합: 200+100명 중 100명 이김", ctx.eval("C.blendedPercentile(50, 100, 100, 200)"), (50 * 200 + 100 * 100) / 300, 1e-9)
    check_true("혼합: 상한 99.5 클램프", ctx.eval("C.blendedPercentile(99.5, 999, 999, 200)") <= 99.5)
    check_true("혼합: beaten > stored 보정", ctx.eval("C.blendedPercentile(50, 500, 10, 200) <= C.blendedPercentile(50, 10, 10, 200)"))

    check("topFromPercentile 88", ctx.eval("C.topFromPercentile(88)"), 12)
    check("topFromPercentile 50", ctx.eval("C.topFromPercentile(50)"), 50)
    check("topFromPercentile 99.5 → 1", ctx.eval("C.topFromPercentile(99.5)"), 1)
    check("topFromPercentile 0.5 → 99", ctx.eval("C.topFromPercentile(0.5)"), 99)

    print("\n[3. PlayCore — 등급 · 검증 · 보드 · 레벨]")
    grade_cases = [
        ("gradeReaction(100)", "C.gradeReaction(100)", "lightning"),
        ("gradeReaction(200)", "C.gradeReaction(200)", "lightning"),
        ("gradeReaction(201)", "C.gradeReaction(201)", "eagle"),
        ("gradeReaction(240)", "C.gradeReaction(240)", "eagle"),
        ("gradeReaction(241)", "C.gradeReaction(241)", "good"),
        ("gradeReaction(290)", "C.gradeReaction(290)", "good"),
        ("gradeReaction(291)", "C.gradeReaction(291)", "slow"),
        ("gradeReaction(350)", "C.gradeReaction(350)", "slow"),
        ("gradeReaction(351)", "C.gradeReaction(351)", "turtle"),
        ("gradeSequence(15)", "C.gradeSequence(15)", "lightning"),
        ("gradeSequence(15.01)", "C.gradeSequence(15.01)", "great"),
        ("gradeSequence(22)", "C.gradeSequence(22)", "great"),
        ("gradeSequence(22.01)", "C.gradeSequence(22.01)", "good"),
        ("gradeSequence(30)", "C.gradeSequence(30)", "good"),
        ("gradeSequence(30.01)", "C.gradeSequence(30.01)", "slow"),
        ("gradeSequence(45)", "C.gradeSequence(45)", "slow"),
        ("gradeSequence(45.01)", "C.gradeSequence(45.01)", "turtle"),
        ("gradeMemory(0)", "C.gradeMemory(0)", "start"),
        ("gradeMemory(1)", "C.gradeMemory(1)", "start"),
        ("gradeMemory(2)", "C.gradeMemory(2)", "growing"),
        ("gradeMemory(3)", "C.gradeMemory(3)", "growing"),
        ("gradeMemory(4)", "C.gradeMemory(4)", "good"),
        ("gradeMemory(5)", "C.gradeMemory(5)", "good"),
        ("gradeMemory(6)", "C.gradeMemory(6)", "great"),
        ("gradeMemory(7)", "C.gradeMemory(7)", "great"),
        ("gradeMemory(8)", "C.gradeMemory(8)", "genius"),
        ("gradeMemory(12)", "C.gradeMemory(12)", "genius"),
    ]
    for name, expr, want in grade_cases:
        check(name, pj(jsval(ctx, expr)), want)

    check("mean([10,20,30])", ctx.eval("C.mean([10,20,30])"), 20)
    check("mean([])", ctx.eval("C.mean([])"), 0)
    check("roundTo(18.426, 2)", ctx.eval("C.roundTo(18.426, 2)"), 18.43)
    check("roundTo(2.5, 0)", ctx.eval("C.roundTo(2.5, 0)"), 3)

    valid_cases = [
        ("reaction 50", "C.isValidValue('reaction', 50)", True),
        ("reaction 49", "C.isValidValue('reaction', 49)", False),
        ("reaction 60000", "C.isValidValue('reaction', 60000)", True),
        ("reaction 60001", "C.isValidValue('reaction', 60001)", False),
        ("sequence 1", "C.isValidValue('sequence', 1)", True),
        ("sequence 0.5", "C.isValidValue('sequence', 0.5)", True),
        ("sequence 0.4", "C.isValidValue('sequence', 0.4)", False),
        ("sequence 3600", "C.isValidValue('sequence', 3600)", True),
        ("memory 0", "C.isValidValue('memory', 0)", True),
        ("memory 30", "C.isValidValue('memory', 30)", True),
        ("memory 31", "C.isValidValue('memory', 31)", False),
        ("memory 문자열", "C.isValidValue('memory', '5')", False),
        ("NaN", "C.isValidValue('reaction', NaN)", False),
        ("없는 게임", "C.isValidValue('nope', 5)", False),
    ]
    for name, expr, want in valid_cases:
        check("isValidValue " + name, pj(jsval(ctx, expr)), want)

    check("makeBoard 길이 25", ctx.eval("C.makeBoard().length"), 25)
    check("makeBoard 1~25 순열", ctx.eval("C.makeBoard().slice().sort(function(a,b){return a-b;}).join(',')"), ",".join(str(i) for i in range(1, 26)))
    check("makeBoard 중복 없음", ctx.eval("(function(){var b=C.makeBoard();var s={};for(var i=0;i<b.length;i++){if(s[b[i]])return false;s[b[i]]=true;}return true;})()"), True)
    check("makeBoard 결정적 rng", ctx.eval("(function(){var k=0;var r=function(){k=(k*9301+49297)%233280;return k/233280;};return C.makeBoard(r).join(',');})()"),
          ctx.eval("(function(){var k=0;var r=function(){k=(k*9301+49297)%233280;return k/233280;};return C.makeBoard(r).join(',');})()"))
    check("shuffle 원본 불변", ctx.eval("(function(){var a=[1,2,3,4,5];C.shuffle(a);return a.join(',');})()"), "1,2,3,4,5")
    check("makeBoard 서로 다른 시드 → 다른 순서", ctx.eval("(function(){var a=C.shuffle([1,2,3,4,5],function(){return 0;});var b=C.shuffle([1,2,3,4,5],function(){return 0.99;});return a.join(',')!==b.join(',');})()"), True)

    grid_cases = [(1, 3), (2, 3), (3, 4), (4, 4), (5, 5), (9, 5), (20, 5)]
    for lv, want in grid_cases:
        check(f"gridSizeForLevel({lv})", ctx.eval(f"C.gridSizeForLevel({lv})"), want)
    cell_cases = [(1, 3, 3), (2, 3, 4), (3, 4, 5), (4, 4, 6), (5, 5, 7), (10, 5, 12), (20, 5, 22), (25, 5, 22)]
    for lv, grid, want in cell_cases:
        check(f"cellsForLevel({lv},{grid})", ctx.eval(f"C.cellsForLevel({lv},{grid})"), want)
    check("cellsForLevel 기본 grid 자동", ctx.eval("C.cellsForLevel(3)"), 5)
    check("memoryShowMs(1,3) 기본값", ctx.eval("C.memoryShowMs(1,3)"), 700 + 300 * 3)

    print("\n[4. PlayCore — 점수 표기 · 공유]")
    check("formatScore reaction ko", pj(jsval(ctx, "C.formatScore('reaction', 245.4)")), "245ms")
    check("formatScore sequence ko", pj(jsval(ctx, "C.formatScore('sequence', 18.4)")), "18.40초")
    check("formatScore memory ko", pj(jsval(ctx, "C.formatScore('memory', 5)")), "레벨 5")
    ctx.eval("window.__testLang = 'en';")
    check("formatScore sequence en", pj(jsval(ctx, "C.formatScore('sequence', 18.4)")), "18.40s")
    check("formatScore memory en", pj(jsval(ctx, "C.formatScore('memory', 5)")), "Level 5")
    check("buildShareUrl en", pj(jsval(ctx, "C.buildShareUrl('reaction', 245, 12)")), "https://play.1yeol.com/en/?game=reaction&score=245&p=12&v=1")
    ctx.eval("window.__testLang = 'ko';")
    check("buildShareUrl ko", pj(jsval(ctx, "C.buildShareUrl('reaction', 245, 12)")), "https://play.1yeol.com/?game=reaction&score=245&p=12&v=1")
    check("buildShareUrl top 생략", pj(jsval(ctx, "C.buildShareUrl('memory', 5, null)")), "https://play.1yeol.com/?game=memory&score=5&v=1")

    check("parseShareQuery 정상", pj(jsval(ctx, "C.parseShareQuery('?game=reaction&score=245&p=12&v=1')")), {"game": "reaction", "score": 245, "top": 12})
    check("parseShareQuery p 없음", pj(jsval(ctx, "C.parseShareQuery('?game=memory&score=5')")), {"game": "memory", "score": 5, "top": None})
    check("parseShareQuery p 클램프", pj(jsval(ctx, "C.parseShareQuery('?game=sequence&score=18.42&p=150')")), {"game": "sequence", "score": 18.42, "top": 99})
    check("parseShareQuery 잘못된 게임", pj(jsval(ctx, "C.parseShareQuery('?game=nope&score=5')")), None)
    check("parseShareQuery 범위 밖 점수", pj(jsval(ctx, "C.parseShareQuery('?game=memory&score=999')")), None)
    check("parseShareQuery 점수 없음", pj(jsval(ctx, "C.parseShareQuery('?game=memory')")), None)
    check("parseShareQuery 빈 문자열", pj(jsval(ctx, "C.parseShareQuery('')")), None)
    check("clipText", pj(jsval(ctx, "C.clipText('abcdef', 4)")), "abc…")
    check("clipText 짧음", pj(jsval(ctx, "C.clipText('abc', 4)")), "abc")

    print("\n[5. Functions API 헬퍼 (QuickJS) ↔ Python 패리티]")
    fn_src = re.sub(r"^export\s+", "", api_src, flags=re.M)
    exported = (
        "GAMES, GAME_KEYS, ADSENSE_SLOTS, ADSENSE_CLIENT, BASELINE_WEIGHT, RATE_LIMIT_DEFAULT, "
        "gradeReaction, gradeSequence, gradeMemory, gradeFor, normalCdf, baselinePercentile, "
        "blendedPercentile, topFromPercentile, validateScore, roundTo, round1, clamp, avgForGame, rateLimit"
    )
    fctx = quickjs.Context()
    fctx.eval("var P = (function(){\n" + fn_src + "\nreturn { " + exported + " };\n})();")

    check("AdsSlot 상단", pj(jsval(fctx, "P.ADSENSE_SLOTS")), {"top": "1126050140", "mid": "7499886808", "bottom": "9906044944"})
    check("게시자", pj(jsval(fctx, "P.ADSENSE_CLIENT")), "ca-pub-3132562341790872")
    check("게임 목록", pj(jsval(fctx, "P.GAME_KEYS")), ["reaction", "sequence", "memory"])

    py_blend_cases = [(50, 0, 0), (50, 100, 100), (80, 10, 40), (20, 300, 300), (99.5, 5, 5)]
    for base, beaten, stored in py_blend_cases:
        js_v = fctx.eval(f"P.blendedPercentile({base}, {beaten}, {stored}, 200)")
        py_v = local_server.blended_percentile(base, beaten, stored, 200)
        check_close(f"blendedPercentile({base},{beaten},{stored}) JS↔Py", js_v, py_v, 1e-9)

    parity_cases = [
        ("reaction", 100), ("reaction", 180), ("reaction", 200), ("reaction", 240), ("reaction", 273),
        ("reaction", 300), ("reaction", 350), ("reaction", 500),
        ("sequence", 8), ("sequence", 15), ("sequence", 22), ("sequence", 25), ("sequence", 30),
        ("sequence", 45), ("sequence", 90),
        ("memory", 0), ("memory", 1), ("memory", 2), ("memory", 4), ("memory", 5), ("memory", 6), ("memory", 8), ("memory", 12),
    ]
    for game, val in parity_cases:
        js_p = fctx.eval(f"P.baselinePercentile('{game}', {val})")
        py_p = local_server.baseline_percentile(game, val)
        check_close(f"baselinePercentile({game},{val}) JS↔Py", js_p, py_p, 1e-9)
        js_g = pj(jsval(fctx, f"P.gradeFor('{game}', {val})"))
        py_g = local_server.grade_for(game, val)
        check(f"gradeFor({game},{val}) JS↔Py", js_g, py_g)

    for val in (88, 50, 12.4, 99.5, 0.5):
        check(f"topFromPercentile({val}) JS↔Py", fctx.eval(f"P.topFromPercentile({val})"), local_server.top_from_percentile(val))

    validate_cases = [
        ({"game": "reaction", "value": 245}, "ok"),
        ({"game": "reaction", "value": "245"}, "ok"),
        ({"game": "reaction", "value": 49}, "validation"),
        ({"game": "reaction", "value": 60001}, "validation"),
        ({"game": "reaction", "value": "abc"}, "validation"),
        ({"game": "reaction", "value": None}, "validation"),
        ({"game": "nope", "value": 100}, "validation"),
        ({"game": "sequence", "value": 18.426}, "ok"),
        ({"game": "sequence", "value": 0.5}, "ok"),
        ({"game": "sequence", "value": 0.4}, "validation"),
        ({"game": "memory", "value": 5}, "ok"),
        ({"game": "memory", "value": 5.5}, "validation"),
        ({"game": "memory", "value": 31}, "validation"),
        ({"game": "memory", "value": 0}, "ok"),
        ({"game": "memory", "value": 3, "lang": "en"}, "ok"),
        ({"game": "memory", "value": 3, "lang": "fr"}, "ok"),
    ]
    for body, want in validate_cases:
        j = pj(jsval(fctx, "P.validateScore(" + json.dumps(body, ensure_ascii=False) + ").code"))
        py = local_server.validate_score(body)["code"]
        check(f"validateScore {body} code", j, want)
        check(f"validateScore {body} JS↔Py", j, py)

    norm = pj(jsval(fctx, "P.validateScore({game:'sequence', value:18.426, lang:'en'}).data"))
    pyn = local_server.validate_score({"game": "sequence", "value": 18.426, "lang": "en"})["data"]
    check_close("sequence 2자리 반올림 JS", norm["value"], 18.43, 1e-9)
    check_close("sequence 2자리 반올림 Py", pyn["value"], 18.43, 1e-9)
    check("lang en 유지", norm["lang"], "en")
    check("lang 미지원 → ko", local_server.validate_score({"game": "reaction", "value": 200, "lang": "fr"})["data"]["lang"], "ko")
    check("lang 미지원 → ko (JS)", pj(jsval(fctx, "P.validateScore({game:'reaction', value:200, lang:'fr'}).data.lang")), "ko")

    check("round1(4.44)", fctx.eval("P.round1(4.44)"), 4.4)
    check("round1(4.45)", fctx.eval("P.round1(4.45)"), 4.5)
    check("round1(null)", pj(jsval(fctx, "P.round1(null)")), None)
    check("avgForGame reaction 반올림", fctx.eval("P.avgForGame('reaction', 245.6)"), 246)
    check("avgForGame sequence 2자리", fctx.eval("P.avgForGame('sequence', 18.4261)"), 18.43)
    check("rateLimit 기본", fctx.eval("P.rateLimit({})"), 200)
    check("rateLimit env", fctx.eval("P.rateLimit({RATE_LIMIT_PER_HOUR: '50'})"), 50)

    print("\n[6. 정적 패리티 · 설정]")
    for token in [
        "/api/health", "/api/config", "/api/stats", "/api/percentile", "/api/scores",
        "rate_limited", "validation", "spam", "method_not_allowed",
        "not_found", "too_large", "invalid_json", "play-scores-v1",
    ]:
        check_true(f"JS API · Python 서버에 '{token}'", token in api_src and token in py_src)
    check_true("JS API에 db_not_configured", "db_not_configured" in api_src)
    check_true("JS API에 server_error", "server_error" in api_src)

    for token in ["1126050140", "7499886808", "9906044944", "ca-pub-3132562341790872"]:
        check_true(f"API 코드에 {token}", token in api_src)
        check_true(f"Python 서버에 {token}", token in py_src)
        check_true(f"KO HTML에 {token}", token in html_ko)
        check_true(f"EN HTML에 {token}", token in html_en)

    check_true("schema scores 테이블", "CREATE TABLE IF NOT EXISTS scores" in schema)
    check_true("schema rate_events 테이블", "CREATE TABLE IF NOT EXISTS rate_events" in schema)
    check_true("schema 인덱스(game,value)", "idx_scores_game_value" in schema)
    check_true("wrangler D1 binding DB", 'binding = "DB"' in wrangler and 'database_name = "play-games-db"' in wrangler)
    check_true("wrangler pages build output", 'pages_build_output_dir = "public"' in wrangler)

    if fails:
        print(f"\n❌ FAIL {len(fails)}건 / PASS {passes}건")
        for f in fails:
            print("  -", f)
        sys.exit(1)
    print(f"\n✅ 전체 {passes}건 통과")


if __name__ == "__main__":
    main()
