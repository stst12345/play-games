#!/usr/bin/env python3
"""🎮 미니게임 허브 — Playwright UI · 실동작 테스트 + 스크린샷.

실행:
  LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py

검증 범위:
  - 허브(3게임 카드·최고기록·광고 3슬롯·JSON-LD) / 반응속도 5회 측정·성급한 클릭 무효·키보드 시작
  - 1~25 숫자판(중복/순열·실수 카운트·순서 터치 완료) / 기억력 패턴(레벨 상승·오답 종료)
  - 결과: 등급·백분위(API) · canvas 결과 카드 PNG 다운로드 · 도전 링크 복사 · localStorage 최고기록
  - 도전장 랜딩(?game&score&p) · 서버 장애 시 로컬 폴백(data-source=local)
  - KR/EN 토글·/en/ 정적 페이지·모바일 390×844 가로 넘침 0 · pageerror 0
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import threading
import xml.etree.ElementTree as ET

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import local_server  # noqa: E402

SHOTS = ROOT / "screenshots"
OUT = ROOT / "tests" / "_out"
SHOTS.mkdir(exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

passes = 0
fails: list[str] = []


def check(name, ok, detail=""):
    global passes
    ok = bool(ok)
    if ok:
        passes += 1
    print(("  PASS " if ok else "  FAIL ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        fails.append(name)


def eq(name, got, want):
    check(name, got == want, f"got={got!r} want={want!r}" if got != want else "")


def contains(name, text, sub):
    check(name, isinstance(text, str) and sub in text, f"{sub!r} not in {str(text)[:80]!r}" if not (isinstance(text, str) and sub in text) else "")


FAST_TIMING = """
window.PLAY_TIMING = {
  reactionMinMs: 200, reactionMaxMs: 260, reactionNextMs: 40,
  countdownStepMs: 15,
  memoryBaseMs: 350, memoryPerCellMs: 20, memoryNextMs: 40, memoryRevealMs: 60
};
"""

AD_STUB = """
(function(){
  var pre = (window.adsbygoogle && window.adsbygoogle.length) ? window.adsbygoogle.length : 0;
  window.__adPushes = pre;
  window.adsbygoogle = window.adsbygoogle || [];
  window.adsbygoogle.push = function(){ window.__adPushes += 1; return 1; };
})();
"""


def new_context(browser, mobile=False, timing=True, locale="ko-KR"):
    kw = {"viewport": {"width": 1440, "height": 900}, "locale": locale} if not mobile else {
        "viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2, "locale": locale,
    }
    ctx = browser.new_context(**kw)
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    if timing:
        ctx.add_init_script(FAST_TIMING)
    # 외부 광고 스크립트는 고정 스텁으로 대체 (외부 요청 0건 · push 횟수 검증)
    ctx.route("**/pagead2.googlesyndication.com/**", lambda route: route.fulfill(status=200, content_type="application/javascript", body=AD_STUB))
    ctx.route("**/googleads.g.doubleclick.net/**", lambda route: route.fulfill(status=200, content_type="application/javascript", body=""))
    ctx.route("**/fundingchoicesmessages.google.com/**", lambda route: route.fulfill(status=204, body=""))
    return ctx


def err_hooks(page, store):
    page.on("pageerror", lambda e: store.append("pageerror: " + str(e)))
    # 의도적으로 차단/500 응답한 API 요청의 브라우저 네트워크 로그는 제외하고, 그 밖의 콘솔 오류만 기록한다.
    page.on("console", lambda m: store.append("console: " + m.text) if (m.type == "error" and "Failed to load resource" not in m.text) else None)


def overflow_x(page):
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def canvas_metrics(page):
    return page.evaluate("""() => {
      const c = document.getElementById('result-canvas');
      const ctx = c.getContext('2d');
      const d = ctx.getImageData(0, 0, c.width, c.height).data;
      const colors = new Set();
      let nonEmpty = 0;
      for (let i = 0; i < d.length; i += 4000) {
        colors.add(d[i] + ',' + d[i+1] + ',' + d[i+2]);
        if (d[i] || d[i+1] || d[i+2]) nonEmpty++;
      }
      return { w: c.width, h: c.height, colors: colors.size, nonEmpty };
    }""")


def play_reaction_rounds(page, rounds=5, shot_go=None, delay_ms=130):
    for i in range(rounds):
        page.wait_for_selector('#reaction-zone[data-state="go"]', timeout=8000)
        if shot_go and i == 0:
            page.screenshot(path=str(shot_go))
        if delay_ms:
            # 자동화 클릭은 사람보다 너무 빨라(100ms 미만) 순위표 등재 기준에 걸리므로 사람 반응 시간대(~130ms+)로 맞춘다.
            page.wait_for_timeout(delay_ms)
        page.click("#reaction-zone")


def api_get(base, path):
    import urllib.request
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    db_file = OUT / "ui-test.db"
    if db_file.exists():
        db_file.unlink()
    httpd, port = local_server.make_server(db_path=db_file, port=0, env={})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    print("local server:", base)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # ───────────────── 1. 데스크톱 KR 허브 ─────────────────
        print("\n[1. 데스크톱 KR 허브]")
        ctx = new_context(browser)
        page = ctx.new_page()
        errs: list[str] = []
        err_hooks(page, errs)
        page.goto(base + "/", wait_until="load")
        eq("html lang=ko", page.evaluate("document.documentElement.lang"), "ko")
        contains("title", page.title(), "미니게임 허브")
        eq("hero h1", page.inner_text("h1"), "두뇌·반응속도 미니게임 3종, 1분이면 끝!")
        eq("게임 카드 3개", page.locator(".game-card").count(), 3)
        eq("플레이 버튼 3개", page.locator("[data-play]").count(), 3)
        for g in ("reaction", "sequence", "memory"):
            eq(f"최고기록 {g} 초기 문구", page.inner_text(f"#best-{g}"), "아직 기록이 없어요")
        eq("adsbygoogle ins 3개", page.locator("ins.adsbygoogle").count(), 3)
        slots = page.eval_on_selector_all("ins.adsbygoogle", "els => els.map(e => e.getAttribute('data-ad-slot'))")
        eq("광고 슬롯 ID 순서", slots, ["1126050140", "7499886808", "9906044944"])
        eq("광고 push 3회", page.evaluate("window.__adPushes"), 3)
        check("가로 넘침 없음(허브)", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        ld = json.loads(page.eval_on_selector('script[type="application/ld+json"]', "e => e.textContent"))
        eq("DOM JSON-LD 타입", [n["@type"] for n in ld["@graph"]], ["WebApplication", "FAQPage"])
        eq("DOM FAQ 6개", len(ld["@graph"][1]["mainEntity"]), 6)
        eq("허브 FAQ details 6개", page.locator("details.faq-item").count(), 6)
        eq("섹션 앵커 about/faq 존재", page.locator("#about").count() + page.locator("#faq").count(), 2)

        # ── 허브 실시간 TOP 10 순위표 (빈 상태·탭) ──
        check("허브 순위표 섹션 표시", page.is_visible("#leaderboard") and page.is_visible("#lb-hub"))
        eq("허브 순위표 제목", page.inner_text("#lb-title"), "🏆 실시간 TOP 10 순위표")
        eq("허브 순위표 게임 탭 3개", page.locator("#lb-hub [data-lb-game]").count(), 3)
        eq("허브 순위표 기간 탭 2개", page.locator("#lb-hub [data-lb-period]").count(), 2)
        eq("기본 게임 탭 reaction 선택", page.get_attribute('#lb-hub [data-lb-game="reaction"]', "aria-selected"), "true")
        eq("기본 기간 탭 all 선택", page.get_attribute('#lb-hub [data-lb-period="all"]', "aria-selected"), "true")
        page.wait_for_selector("#lb-hub .lb-empty", timeout=5000)
        contains("빈 순위표 안내", page.inner_text("#lb-hub .lb-empty"), "아직 순위표에 등록된 기록이 없어요")
        check("허브 가로 넘침 없음(순위표 포함)", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.click('#lb-hub [data-lb-game="sequence"]')
        page.wait_for_function("window.PlayGame.lbState.hub.game === 'sequence' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        eq("게임 탭 전환 → sequence 선택", page.get_attribute('#lb-hub [data-lb-game="sequence"]', "aria-selected"), "true")
        eq("게임 탭 전환 → reaction 해제", page.get_attribute('#lb-hub [data-lb-game="reaction"]', "aria-selected"), "false")
        page.click('#lb-hub [data-lb-period="today"]')
        page.wait_for_function("window.PlayGame.lbState.hub.period === 'today' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        eq("기간 탭 전환 → today 선택", page.get_attribute('#lb-hub [data-lb-period="today"]', "aria-selected"), "true")
        page.click('#lb-hub [data-lb-game="reaction"]')
        page.click('#lb-hub [data-lb-period="all"]')
        page.wait_for_function("window.PlayGame.lbState.hub.game === 'reaction' && window.PlayGame.lbState.hub.period === 'all' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        page.screenshot(path=str(SHOTS / "01-home-desktop-ko.png"))

        # ───────────────── 2. 반응속도 ─────────────────
        print("\n[2. 반응속도 테스트]")
        page.click('[data-play="reaction"]')
        check("게임뷰 표시", page.is_visible("#game-view") and page.is_visible("#panel-reaction"))
        check("게임뷰에서 허브 순위표 섹션 숨김", not page.is_visible("#leaderboard"))
        eq("게임 제목", page.inner_text("#game-title"), "반응속도 테스트")
        eq("초기 상태 idle", page.get_attribute("#reaction-zone", "data-state"), "idle")

        # 성급한 클릭 → early → 다시 탭하면 wait
        page.click("#reaction-zone")
        eq("첫 클릭 후 wait", page.get_attribute("#reaction-zone", "data-state"), "wait")
        page.click("#reaction-zone")
        eq("대기 중 클릭 → early", page.get_attribute("#reaction-zone", "data-state"), "early")
        contains("early 문구", page.inner_text("#reaction-title"), "너무 빨랐어요")
        page.click("#reaction-zone")
        eq("early 후 재시작 wait", page.get_attribute("#reaction-zone", "data-state"), "wait")

        # 5회 정상 측정 (첫 go 순간 스크린샷)
        shot_go = None
        for i in range(5):
            page.wait_for_selector('#reaction-zone[data-state="go"]', timeout=8000)
            if i == 0:
                page.screenshot(path=str(SHOTS / "02-reaction-go.png"))
                contains("go 문구", page.inner_text("#reaction-title"), "지금 탭하세요")
            page.wait_for_timeout(130)
            page.click("#reaction-zone")
            if i < 4:
                page.wait_for_selector('#reaction-zone[data-state="between"], #reaction-zone[data-state="wait"], #reaction-zone[data-state="go"]', timeout=3000)
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        check("결과 패널 표시", page.is_visible("#result-panel"))
        check("게임 패널 숨김", not page.is_visible("#panel-reaction"))
        eq("결과 제목", page.inner_text("#res-title"), "반응속도 테스트")
        eq("결과 라벨", page.inner_text("#res-label"), "평균 반응속도")
        score_txt = page.inner_text("#res-score")
        check("결과 점수 ms 표기", bool(re.match(r"^\d+ms$", score_txt)), score_txt)
        check("등급 표시", len(page.inner_text("#res-grade")) > 2, page.inner_text("#res-grade"))
        contains("상위 %", page.inner_text("#res-top"), "전체 참여자 중 상위")
        contains("백분위 문구", page.inner_text("#res-percent"), "%보다 빠릅니다")
        contains("참여자 수", page.inner_text("#res-stats"), "명이 기록했어요")
        check("로컬 폴백 안내 숨김(API 성공)", not page.is_visible("#res-local-note"))
        check("신기록 문구 숨김(첫 기록)", not page.is_visible("#res-newbest"))

        cm = canvas_metrics(page)
        eq("결과 카드 캔버스 1080×1080", (cm["w"], cm["h"]), (1080, 1080))
        check("결과 카드 픽셀 그려짐", cm["colors"] > 8 and cm["nonEmpty"] > 100, str(cm))
        page.screenshot(path=str(SHOTS / "03-reaction-result.png"))

        # ── 결과 화면 경쟁 문구 · 닉네임 검증 · 순위표 등록 ──
        page.wait_for_selector("#res-rank-box:not([hidden])", timeout=5000)
        contains("경쟁 문구 1위", page.inner_text("#res-rank-line"), "현재 전체 1위")
        contains("경쟁 문구 문장", page.inner_text("#res-rank-line"), "최고 기록")
        check("닉네임 폼 표시(등재 기준 충족)", page.is_visible("#lb-form"))
        page.wait_for_selector("#lb-result .lb-empty", timeout=5000)
        check("등록 전 결과 순위표 빈 안내", page.locator("#lb-result .lb-empty").count() == 1, page.inner_text("#lb-result .lb-list"))
        rev_score = int(score_txt.replace("ms", ""))
        # 클라이언트 검증: 짧은 닉네임·태그·비속어는 요청없이 바로 안내
        page.fill("#lb-nickname", "A")
        page.click("#lb-submit")
        contains("닉네임 1자 오류", page.inner_text("#lb-form-msg"), "2~12자")
        check("닉네임 입력 오류 표시", page.is_visible("#lb-form") and "is-invalid" in page.get_attribute("#lb-nickname", "class"))
        page.fill("#lb-nickname", "<b>x</b>")
        page.click("#lb-submit")
        contains("닉네임 태그 오류", page.inner_text("#lb-form-msg"), "한글, 영문, 숫자")
        page.fill("#lb-nickname", "시발")
        page.click("#lb-submit")
        contains("닉네임 비속어 오류", page.inner_text("#lb-form-msg"), "사용할 수 없는 단어")
        eq("검증 실패 시 미등록 유지", api_get(base, "/api/leaderboard?game=reaction&period=all")["count"], 0)
        page.fill("#lb-nickname", "  테스터1  ")
        page.click("#lb-submit")
        page.wait_for_selector("#lb-form", state="hidden", timeout=5000)
        page.wait_for_selector("#lb-form-done:not([hidden])", timeout=5000)
        contains("등록 완료 닉네임", page.inner_text("#lb-form-done"), "테스터1")
        contains("등록 완료 순위", page.inner_text("#lb-form-done"), "현재 전체 1위")
        page.wait_for_selector("#lb-result .lb-row.is-mine", timeout=5000)
        contains("결과 순위표 닉네임", page.inner_text("#lb-result .lb-row .lb-nick"), "테스터1")
        contains("결과 순위표 내 기록 배지", page.inner_text("#lb-result .lb-row.is-mine"), "내 기록")
        check("결과 순위표 1위 금메달 배지", "medal-1" in page.get_attribute("#lb-result .lb-row .lb-rank", "class"), page.get_attribute("#lb-result .lb-row .lb-rank", "class"))
        contains("결과 순위표 점수", page.inner_text("#lb-result .lb-row .lb-score"), score_txt)
        contains("결과 순위표 요약", page.inner_text("#lb-result .lb-summary"), "참여 1명 · 1위")
        mine_ls = page.evaluate("JSON.parse(localStorage.getItem('play_mine_v1') || '{}')")
        eq("localStorage play_mine_v1", mine_ls.get("reaction"), {"nickname": "테스터1", "score": rev_score})
        lb_api = api_get(base, "/api/leaderboard?game=reaction&period=all")
        eq("API 순위표에 등록", (lb_api["count"], lb_api["entries"][0]["nickname"], lb_api["entries"][0]["score"]), (1, "테스터1", rev_score))
        eq("등록 후 통계 count 유지", api_get(base, "/api/stats?game=reaction")["stats"]["reaction"]["count"], 1)
        dup = page.evaluate("""async () => {
            const id = window.PlayGame.getResult().scoreId;
            const r = await fetch('/api/scores', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({scoreId: id, nickname: 'Again'})});
            return { status: r.status, body: await r.json() };
        }""")
        eq("같은 기록 재등록 409", (dup["status"], dup["body"].get("error")), (409, "already_registered"))
        # 결과 순위표 기간/게임 탭
        page.click('#lb-result [data-lb-period="today"]')
        page.wait_for_function("window.PlayGame.lbState.result.period === 'today' && !window.PlayGame.lbState.result.loading", timeout=5000)
        check("결과 순위표 오늘 탭에도 표시", page.locator("#lb-result .lb-row.is-mine").count() == 1)
        page.click('#lb-result [data-lb-game="memory"]')
        page.wait_for_function("window.PlayGame.lbState.result.game === 'memory' && !window.PlayGame.lbState.result.loading", timeout=5000)
        contains("결과 순위표 기억력 탭 빈 안내", page.inner_text("#lb-result .lb-list"), "아직 순위표에 등록된 기록이 없어요")
        page.click('#lb-result [data-lb-game="reaction"]')
        page.click('#lb-result [data-lb-period="all"]')
        page.wait_for_function("window.PlayGame.lbState.result.game === 'reaction' && window.PlayGame.lbState.result.period === 'all' && !window.PlayGame.lbState.result.loading", timeout=5000)
        page.screenshot(path=str(SHOTS / "17-reaction-result-leaderboard.png"))

        # 결과 카드 PNG 저장
        with page.expect_download(timeout=8000) as dl_info:
            page.click("#res-save")
        dl = dl_info.value
        eq("다운로드 파일명", dl.suggested_filename, "play-reaction-result.png")
        png_path = OUT / "play-reaction-result.png"
        dl.save_as(str(png_path))
        raw = png_path.read_bytes()
        check("PNG 시그니처", raw[:8] == b"\x89PNG\r\n\x1a\n")
        check("PNG 크기 10KB 이상", len(raw) > 10000, f"{len(raw)} bytes")

        # 도전 링크 복사
        page.click("#res-copy")
        page.wait_for_function("document.getElementById('res-copy-msg').textContent.includes('복사됨')", timeout=5000)
        eq("복사 완료 문구", page.inner_text("#res-copy-msg"), "✓ 복사됨!")
        clip = page.evaluate("navigator.clipboard.readText()")
        contains("클립보드 도전 링크", clip, "https://play.1yeol.com/?game=reaction&score=")
        contains("클립보드 상위 % 포함", clip, "&p=")
        check("클립보드 링크 v=1", clip.endswith("&v=1"), clip)

        # localStorage 최고 기록 · API 저장 확인
        bests = page.evaluate("JSON.parse(localStorage.getItem('play_best_v1') || '{}')")
        eq("localStorage best reaction", bests.get("reaction"), int(score_txt.replace("ms", "")))
        st = api_get(base, "/api/stats?game=reaction")["stats"]["reaction"]
        eq("API 반응속도 저장 1건", st["count"], 1)
        check("API avg = 내 기록", st["avg"] == int(score_txt.replace("ms", "")), f"{st['avg']} vs {score_txt}")

        # 다시 도전 → 키보드(Space)로 시작
        page.click("#res-again")
        check("다시 도전 → reaction 패널", page.is_visible("#panel-reaction") and not page.is_visible("#result-panel"))
        eq("재시작 idle", page.get_attribute("#reaction-zone", "data-state"), "idle")
        page.focus("#reaction-zone")
        page.keyboard.press("Space")
        eq("Space 키로 시작 → wait", page.get_attribute("#reaction-zone", "data-state"), "wait")
        page.click("#btn-back")
        check("뒤로 → 허브", page.is_visible("#hub") and not page.is_visible("#game-view"))
        check("허브 복귀 시 순위표 섹션 다시 표시", page.is_visible("#leaderboard"))
        check("허브 최고기록 표시", page.inner_text("#best-reaction") == score_txt and "has-best" in page.get_attribute("#best-reaction", "class"),
              page.inner_text("#best-reaction"))

        # i18n 실시간 전환: 결과 화면에서 EN
        page.click('[data-play="reaction"]')
        page.click("#reaction-zone")
        page.click("#reaction-zone")  # early
        page.click("#reaction-zone")  # wait again
        play_reaction_rounds(page)
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        page.click('.lang-switch [data-lang="en"]')
        page.wait_for_timeout(150)
        eq("전환 후 html lang=en", page.evaluate("document.documentElement.lang"), "en")
        eq("전환 후 결과 제목 EN", page.inner_text("#res-title"), "Reaction Time Test")
        contains("전환 후 백분위 EN", page.inner_text("#res-percent"), "% of players")
        contains("전환 후 상위 EN", page.inner_text("#res-top"), "Top")
        contain_en = page.inner_text("#res-save")
        contains("전환 후 버튼 EN", contain_en, "Save result card")
        contains("전환 후 URL /en/", page.evaluate("location.pathname"), "/en/")
        contains("전환 후 순위표 경쟁 문구 EN", page.inner_text("#res-rank-line"), "overall")
        contains("전환 후 닉네임 폼 라벨 EN", page.inner_text(".lb-form-label"), "Leave a nickname")
        eq("전환 후 등록 버튼 EN", page.inner_text("#lb-submit"), "Post to leaderboard")
        page.click('.lang-switch [data-lang="ko"]')
        page.wait_for_timeout(150)
        eq("다시 KO 전환", page.inner_text("#res-title"), "반응속도 테스트")
        page.click("#res-other")
        check("다른 게임 보기 → 허브", page.is_visible("#hub"))
        check("허브 최고기록 표시(KO)", page.inner_text("#best-reaction").endswith("ms"), page.inner_text("#best-reaction"))
        # 허브 순위표 — 내 기록 하이라이트 · 탭 전환
        page.wait_for_selector("#lb-hub .lb-row.is-mine", timeout=5000)
        contains("허브 순위표 내 기록 닉네임", page.inner_text("#lb-hub .lb-row.is-mine"), "테스터1")
        contains("허브 순위표 내 기록 배지", page.inner_text("#lb-hub .lb-row.is-mine"), "내 기록")
        eq("허브 순위표 reaction 1건", page.locator("#lb-hub .lb-row").count(), 1)
        contains("허브 순위표 요약", page.inner_text("#lb-hub .lb-summary"), "참여 1명 · 1위")
        page.locator("#leaderboard").scroll_into_view_if_needed()
        page.screenshot(path=str(SHOTS / "18-hub-leaderboard-ko.png"))
        page.click('#lb-hub [data-lb-game="sequence"]')
        page.wait_for_function("window.PlayGame.lbState.hub.game === 'sequence' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        contains("허브 순위표 1~25 빈 안내", page.inner_text("#lb-hub .lb-list"), "아직 순위표에 등록된 기록이 없어요")
        page.click('#lb-hub [data-lb-period="today"]')
        page.wait_for_function("window.PlayGame.lbState.hub.period === 'today' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        eq("허브 순위표 빈 상태 기간 탭 today", page.get_attribute('#lb-hub [data-lb-period="today"]', "aria-selected"), "true")
        page.click('#lb-hub [data-lb-game="reaction"]')
        page.wait_for_function("window.PlayGame.lbState.hub.game === 'reaction' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        check("허브 순위표 오늘 탭에 내 기록", page.locator("#lb-hub .lb-row.is-mine").count() == 1)
        page.click('#lb-hub [data-lb-period="all"]')
        page.wait_for_function("window.PlayGame.lbState.hub.period === 'all' && !window.PlayGame.lbState.hub.loading", timeout=5000)

        # ───────────────── 3. 1~25 숫자 순서 터치 ─────────────────
        print("\n[3. 1~25 숫자 순서 터치]")
        page.click('[data-play="sequence"]')
        check("sequence 패널", page.is_visible("#panel-sequence"))
        eq("seq 시작 전 hud 숨김", page.is_visible("#seq-hud"), False)
        page.click("#seq-start")
        page.wait_for_selector("#seq-board .seq-cell", timeout=5000)
        eq("숫자판 25칸", page.locator("#seq-board .seq-cell").count(), 25)
        nums = page.eval_on_selector_all("#seq-board .seq-cell", "els => els.map(e => e.textContent)")
        eq("1~25 순열", sorted(int(x) for x in nums), list(range(1, 26)))
        check("무작위 배치(1이 첫 칸이 아님)", nums[0] != "1" or nums[24] != "25", nums[:5])
        eq("hud 다음 숫자 1", page.inner_text("#seq-next"), "1")
        page.screenshot(path=str(SHOTS / "04-sequence-board.png"))

        # 잘못된 숫자 → 실수 +1
        page.click('#seq-board .seq-cell[data-n="25"]')
        eq("실수 카운트 1", page.inner_text("#seq-miss"), "1")
        contains("실수 셀 강조 클래스", page.get_attribute('#seq-board .seq-cell[data-n="25"]', "class"), "wrong")

        # 1~25 순서대로 (자동화 클릭이 0.5초 미만으로 너무 빨라지지 않게 아주 짧은 간격 유지)
        for n in range(1, 26):
            page.click(f'#seq-board .seq-cell[data-n="{n}"]')
            if n % 5 == 0:
                page.wait_for_timeout(60)
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        seq_score = page.inner_text("#res-score")
        check("sequence 결과 초 표기", bool(re.match(r"^\d+\.\d{2}초$", seq_score)), seq_score)
        eq("seq 결과 제목", page.inner_text("#res-title"), "1~25 숫자 순서 터치")
        eq("seq 결과 라벨", page.inner_text("#res-label"), "걸린 시간")
        check("seq 등급", len(page.inner_text("#res-grade")) > 2, page.inner_text("#res-grade"))
        contains("seq 상위 %", page.inner_text("#res-top"), "전체 참여자 중 상위")
        contains("seq 참여자 수", page.inner_text("#res-stats"), "1명이 기록했어요")
        st = api_get(base, "/api/stats?game=sequence")["stats"]["sequence"]
        eq("API sequence 저장 1건", st["count"], 1)
        check("API sequence 값 2자리", abs(st["avg"] - float(seq_score.replace("초", ""))) < 0.011, f"{st['avg']} vs {seq_score}")
        # 1~25 매크로/비정상 등재 기준(3.0초 이상) — 자동화 클릭은 보통 3초 미만 → 기준 미달 안내·폼 숨김
        page.wait_for_selector("#res-rank-box:not([hidden])", timeout=5000)
        seq_val = float(seq_score.replace("초", ""))
        if seq_val < 3.0:
            contains("1~25 3초 미만 → 기준 미달 문구", page.inner_text("#res-rank-line"), "순위표 등재 기준")
            contains("1~25 기준 미달 규칙 표시", page.inner_text("#res-rank-line"), "3.0초 이상")
            check("1~25 기준 미달 → 닉네임 폼 숨김", not page.is_visible("#lb-form"))
            check("1~25 기준 미달 → 안내 클래스", "is-ineligible" in page.get_attribute("#res-rank-line", "class"))
            eq("1~25 기준 미달 → 순위표 미등재", api_get(base, "/api/leaderboard?game=sequence&period=all")["count"], 0)
        else:
            check("1~25 3초 이상 → 닉네임 폼 표시", page.is_visible("#lb-form"))
        page.screenshot(path=str(SHOTS / "05-sequence-result.png"))

        # ───────────────── 4. 기억력 패턴 ─────────────────
        print("\n[4. 기억력 패턴 테스트]")
        page.click("#res-other")
        page.click('[data-play="memory"]')
        check("memory 패널", page.is_visible("#panel-memory"))
        page.click("#mem-start")
        page.wait_for_selector("#mem-board .mem-cell.lit", timeout=3000)
        page.screenshot(path=str(SHOTS / "06-memory-show.png"))
        eq("레벨1 판 3×3 = 9칸", page.locator("#mem-board .mem-cell").count(), 9)
        eq("레벨1 hud", page.inner_text("#mem-level"), "레벨 1")
        eq("레벨1 그리드", page.inner_text("#mem-grid"), "3×3 칸")
        eq("레벨1 패턴 3칸", page.locator("#mem-board .mem-cell.lit").count(), 3)
        page.wait_for_function("window.PlayGame.state.mem.phase === 'input'", timeout=4000)

        def clear_memory_level():
            pat = page.evaluate("window.PlayGame.state.mem.pattern.slice()")
            for idx in pat:
                page.click(f'#mem-board .mem-cell[data-idx="{idx}"]')
            return pat

        pat1 = clear_memory_level()
        eq("레벨1 패턴 3칸(상태)", len(pat1), 3)
        page.wait_for_function("window.PlayGame.state.mem.level === 2 && window.PlayGame.state.mem.phase === 'input'", timeout=4000)
        eq("레벨2 판 아직 3×3", page.locator("#mem-board .mem-cell").count(), 9)
        eq("레벨2 패턴 4칸", len(page.evaluate("window.PlayGame.state.mem.pattern")), 4)
        clear_memory_level()
        page.wait_for_function("window.PlayGame.state.mem.level === 3 && window.PlayGame.state.mem.phase === 'input'", timeout=4000)
        eq("레벨3 판 4×4 = 16칸", page.locator("#mem-board .mem-cell").count(), 16)
        eq("레벨3 그리드 라벨", page.inner_text("#mem-grid"), "4×4 칸")
        eq("레벨3 hud", page.inner_text("#mem-level"), "레벨 3")
        pat3 = page.evaluate("window.PlayGame.state.mem.pattern.slice()")
        eq("레벨3 패턴 5칸", len(pat3), 5)
        page.screenshot(path=str(SHOTS / "07-memory-level3.png"))

        # 일부러 오답 → 종료 (최고 레벨 2)
        wrong_idx = next(i for i in range(16) if i not in pat3)
        page.click(f'#mem-board .mem-cell[data-idx="{wrong_idx}"]')
        contains("오답 상태 문구", page.inner_text("#mem-status"), "아쉽게 틀렸어요")
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        eq("memory 결과 = 레벨 2", page.inner_text("#res-score"), "레벨 2")
        eq("memory 결과 라벨", page.inner_text("#res-label"), "최고 레벨")
        contains("memory 등급(성장 중)", page.inner_text("#res-grade"), "성장 중")
        contains("memory 백분위 문구", page.inner_text("#res-percent"), "%보다 높습니다")
        contains("memory 참여자 수", page.inner_text("#res-stats"), "1명이 기록했어요")
        st = api_get(base, "/api/stats?game=memory")["stats"]["memory"]
        eq("API memory 저장 1건", st["count"], 1)
        eq("API memory best 2", st["best"], 2)
        page.screenshot(path=str(SHOTS / "08-memory-result.png"))
        # 기억력 결과 — 경쟁 문구 · 닉네임 등록 · 순위표 즉시 갱신
        page.wait_for_selector("#res-rank-box:not([hidden])", timeout=5000)
        contains("기억력 경쟁 문구", page.inner_text("#res-rank-line"), "현재 전체 1위")
        check("기억력 닉네임 폼 표시", page.is_visible("#lb-form"))
        page.fill("#lb-nickname", "기억왕")
        page.click("#lb-submit")
        page.wait_for_selector("#lb-form-done:not([hidden])", timeout=5000)
        contains("기억력 등록 완료 문구", page.inner_text("#lb-form-done"), "기억왕")
        page.wait_for_selector("#lb-result .lb-row.is-mine", timeout=5000)
        contains("기억력 결과 순위표 닉네임", page.inner_text("#lb-result .lb-row .lb-nick"), "기억왕")
        contains("기억력 결과 순위표 점수", page.inner_text("#lb-result .lb-row .lb-score"), "레벨 2")
        mem_lb = api_get(base, "/api/leaderboard?game=memory&period=all")
        eq("기억력 API 순위표 등재", (mem_lb["count"], mem_lb["entries"][0]["nickname"], mem_lb["entries"][0]["score"]), (1, "기억왕", 2))
        eq("기억력 등록 후 stats count 유지", api_get(base, "/api/stats?game=memory")["stats"]["memory"]["count"], 1)
        page.screenshot(path=str(SHOTS / "19-memory-result-leaderboard.png"))
        bests = page.evaluate("JSON.parse(localStorage.getItem('play_best_v1') || '{}')")
        eq("localStorage best memory", bests.get("memory"), 2)
        check("허브 복귀 후 최고기록 3개 표시", page.evaluate("""() => {
            document.getElementById('res-other').click();
            return document.getElementById('best-reaction').textContent.endsWith('ms')
                && document.getElementById('best-sequence').textContent.endsWith('초')
                && document.getElementById('best-memory').textContent === '레벨 2';
        }"""))
        # 허브 순위표는 마지막 게임(기억력)으로 자동 전환되어 내 기록을 하이라이트
        page.wait_for_function("window.PlayGame.lbState.hub.game === 'memory' && !window.PlayGame.lbState.hub.loading", timeout=5000)
        eq("허브 순위표 마지막 게임 탭", page.get_attribute('#lb-hub [data-lb-game="memory"]', "aria-selected"), "true")
        check("허브 순위표 기억력 내 기록 하이라이트", page.locator("#lb-hub .lb-row.is-mine").count() == 1)
        contains("허브 순위표 기억력 닉네임", page.inner_text("#lb-hub .lb-row.is-mine"), "기억왕")
        check("pageerror/console error 0 (KR 세션)", len(errs) == 0, str(errs[:3]))
        ctx.close()

        # ───────────────── 5. 도전장 랜딩 · 공유 링크 ─────────────────
        print("\n[5. 도전장 랜딩]")
        ctx = new_context(browser)
        page = ctx.new_page()
        errs = []
        err_hooks(page, errs)
        page.goto(base + "/?game=memory&score=5&p=21&v=1", wait_until="load")
        check("도전장 배너 표시", page.is_visible("#challenge"))
        line = page.inner_text("#challenge-line")
        contains("도전장 게임명", line, "기억력 패턴")
        contains("도전장 점수", line, "레벨 5")
        contains("도전장 상위 %", line, "상위 21%")
        page.screenshot(path=str(SHOTS / "09-challenge-banner.png"))
        page.click("#challenge-accept")
        check("도전 수락 → memory 시작", page.is_visible("#panel-memory") and not page.is_visible("#hub"))

        page.goto(base + "/?game=reaction&score=245&p=12&v=1", wait_until="load")
        check("도전장 재표시", page.is_visible("#challenge"))
        contains("도전장 반응속도", page.inner_text("#challenge-line"), "245ms")
        page.click("#challenge-dismiss")
        check("도전장 닫기", not page.is_visible("#challenge"))
        eq("닫기 후 쿼리 제거", page.evaluate("location.search"), "")

        page.goto(base + "/?game=nope&score=1", wait_until="load")
        check("잘못된 공유 링크 무시", not page.is_visible("#challenge"))

        page.goto(base + "/en/?game=sequence&score=18.42&p=20&v=1", wait_until="load")
        line_en = page.inner_text("#challenge-line")
        contains("EN 도전장 게임명", line_en, "1–25 time attack")
        contains("EN 도전장 점수", line_en, "18.42s")
        contains("EN 도전장 상위", line_en, "Top 20%")
        check("EN 도전장 pageerror 0", len(errs) == 0, str(errs[:2]))
        ctx.close()

        # ───────────────── 6. 서버 장애 시 로컬 폴백 ─────────────────
        print("\n[6. D1·API 장애 폴백]")
        ctx = new_context(browser)
        page = ctx.new_page()
        errs = []
        err_hooks(page, errs)
        page.route("**/api/scores", lambda route: route.abort())
        page.route("**/api/leaderboard**", lambda route: route.abort())
        page.goto(base + "/", wait_until="load")
        page.wait_for_selector("#lb-hub .lb-status.is-error", timeout=5000)
        contains("폴백: 순위표 오류 안내", page.inner_text("#lb-hub .lb-status"), "순위표를 불러오지 못했어요")
        check("폴백: 순위표 오류에도 페이지 정상", page.is_visible("#hub") and page.is_visible("#leaderboard"))
        page.click('[data-play="reaction"]')
        page.click("#reaction-zone")
        play_reaction_rounds(page)
        page.wait_for_selector('#result-panel[data-source="local"]', timeout=8000)
        check("폴백: 결과 표시", page.is_visible("#result-panel"))
        check("폴백: 로컬 안내 표시", page.is_visible("#res-local-note"))
        contains("폴백: 로컬 안내 문구", page.inner_text("#res-local-note"), "내장 기준 분포")
        contains("폴백: 백분위 계산됨", page.inner_text("#res-percent"), "%보다 빠릅니다")
        eq("폴백: 참여자 수 문구 없음", page.inner_text("#res-stats"), "")
        contains("폴백: 상위 % 표시", page.inner_text("#res-top"), "상위")
        check("폴백: 경쟁 문구 숨김", not page.is_visible("#res-rank-box"))
        check("폴백: 닉네임 폼 숨김", not page.is_visible("#lb-form"))
        page.wait_for_selector("#lb-result .lb-status.is-error", timeout=5000)
        contains("폴백: 결과 순위표 오류 안내", page.inner_text("#lb-result .lb-status"), "순위표를 불러오지 못했어요")
        bests = page.evaluate("JSON.parse(localStorage.getItem('play_best_v1') || '{}')")
        check("폴백: 기기에 최고기록 저장", isinstance(bests.get("reaction"), int), str(bests))
        page.unroute("**/api/scores")
        page.route("**/api/scores", lambda route: route.fulfill(status=500, content_type="application/json", body='{"ok":false,"error":"server_error"}'))
        page.click("#res-again")
        page.click("#reaction-zone")
        play_reaction_rounds(page)
        page.wait_for_selector('#result-panel[data-source="local"]', timeout=8000)
        check("500 응답도 폴백 동작", page.is_visible("#res-local-note"))
        check("폴백 세션 pageerror 0", len(errs) == 0, str(errs[:2]))
        ctx.close()

        # ───────────────── 7. EN 정적 페이지 ─────────────────
        print("\n[7. EN 정적 페이지]")
        ctx = new_context(browser, locale="en-US")
        page = ctx.new_page()
        errs = []
        err_hooks(page, errs)
        page.goto(base + "/en/", wait_until="load")
        eq("EN html lang", page.evaluate("document.documentElement.lang"), "en")
        contains("EN title", page.title(), "Mini Game Hub")
        eq("EN h1", page.inner_text("h1"), "Three brain & reaction mini games, done in a minute!")
        eq("EN 카드 3개", page.locator(".game-card").count(), 3)
        eq("EN 순위표 제목", page.inner_text("#lb-title"), "🏆 Live TOP 10 Leaderboard")
        eq("EN 기간 탭 라벨", page.inner_text('#lb-hub [data-lb-period="all"]'), "All time")
        eq("EN 게임 탭 라벨", page.inner_text('#lb-hub [data-lb-game="reaction"]'), "Reaction time")
        page.wait_for_function("!window.PlayGame.lbState.hub.loading && window.PlayGame.lbState.hub.data", timeout=5000)
        check("EN 허브 순위표 로드", page.locator("#lb-hub .lb-row").count() >= 1, page.locator("#lb-hub .lb-row").count())
        contains("EN 순위표 요약", page.inner_text("#lb-hub .lb-summary"), "players")
        eq("EN 플레이 버튼 문구", page.inner_text('[data-play="reaction"]'), "Play")
        eq("EN 최고기록 없음 문구", page.inner_text("#best-reaction"), "No record yet")
        eq("EN 탭 제목", page.inner_text('[data-play="reaction"]'), "Play")
        check("EN 광고 push 3", page.evaluate("window.__adPushes") == 3)
        check("EN 가로 넘침 없음", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        ld = json.loads(page.eval_on_selector('script[type="application/ld+json"]', "e => e.textContent"))
        eq("EN JSON-LD inLanguage", ld["@graph"][0]["inLanguage"], "en")
        page.screenshot(path=str(SHOTS / "10-home-desktop-en.png"))

        # EN 으로 반응속도 플레이 → 영어 결과 · /en/ 공유 링크
        page.click('[data-play="reaction"]')
        page.click("#reaction-zone")
        play_reaction_rounds(page)
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        eq("EN 결과 제목", page.inner_text("#res-title"), "Reaction Time Test")
        contains("EN 백분위 문구", page.inner_text("#res-percent"), "% of players")
        contains("EN 상위 문구", page.inner_text("#res-top"), "Top")
        contains("EN 참여자 문구", page.inner_text("#res-stats"), "players so far")
        page.click("#res-copy")
        page.wait_for_function("document.getElementById('res-copy-msg').textContent.includes('Copied')", timeout=5000)
        clip = page.evaluate("navigator.clipboard.readText()")
        contains("EN 도전 링크 /en/", clip, "https://play.1yeol.com/en/?game=reaction&score=")
        # EN 경쟁 문구 · 닉네임 등록
        page.wait_for_selector("#res-rank-box:not([hidden])", timeout=5000)
        contains("EN 경쟁 문구", page.inner_text("#res-rank-line"), "overall")
        check("EN 닉네임 폼 표시", page.is_visible("#lb-form"))
        eq("EN 폼 라벨", page.inner_text(".lb-form-label"), "Leave a nickname to join the leaderboard")
        eq("EN 등록 버튼", page.inner_text("#lb-submit"), "Post to leaderboard")
        eq("EN 입력 placeholder", page.get_attribute("#lb-nickname", "placeholder"), "Nickname (2–12 characters)")
        page.fill("#lb-nickname", "EnglishAce")
        page.click("#lb-submit")
        page.wait_for_selector("#lb-form-done:not([hidden])", timeout=5000)
        contains("EN 등록 완료 문구", page.inner_text("#lb-form-done"), "Posted to the leaderboard as 'EnglishAce'")
        page.wait_for_selector("#lb-result .lb-row.is-mine", timeout=5000)
        contains("EN 결과 순위표 닉네임", page.inner_text("#lb-result .lb-row.is-mine"), "EnglishAce")
        contains("EN 결과 순위표 내 기록 배지", page.inner_text("#lb-result .lb-row.is-mine"), "My record")
        eq("EN 결과 순위표 제목", page.inner_text("#lb-result .lb-result-title"), "🏆 Live TOP 10 Leaderboard")

        # EN → KR 토글
        page.click('.lang-switch [data-lang="ko"]')
        page.wait_for_timeout(150)
        eq("EN→KO lang", page.evaluate("document.documentElement.lang"), "ko")
        eq("EN→KO 결과 제목", page.inner_text("#res-title"), "반응속도 테스트")
        contains("EN→KO 등록 완료 문구", page.inner_text("#lb-form-done"), "닉네임으로 순위표에 등록했어요")
        contains("EN→KO 순위표 제목", page.inner_text("#lb-result .lb-result-title"), "실시간 TOP 10 순위표")
        contains("EN→KO URL", page.evaluate("location.pathname"), "/")
        check("EN 세션 pageerror 0", len(errs) == 0, str(errs[:2]))
        ctx.close()

        # ───────────────── 8. 모바일 390×844 ─────────────────
        print("\n[8. 모바일 390×844]")
        ctx = new_context(browser, mobile=True)
        page = ctx.new_page()
        errs = []
        err_hooks(page, errs)
        page.goto(base + "/", wait_until="load")
        check("모바일 허브 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.wait_for_function("!window.PlayGame.lbState.hub.loading && window.PlayGame.lbState.hub.data", timeout=5000)
        check("모바일 허브 순위표 행 표시", page.locator("#lb-hub .lb-row").count() >= 2, page.locator("#lb-hub .lb-row").count())
        check("모바일 허브 순위표 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.screenshot(path=str(SHOTS / "11-mobile-home.png"))
        page.locator("#leaderboard").scroll_into_view_if_needed()
        page.screenshot(path=str(SHOTS / "20-mobile-leaderboard.png"))
        page.locator("#hub").scroll_into_view_if_needed()
        page.click('[data-play="reaction"]')
        check("모바일 게임뷰 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.click("#reaction-zone")
        page.wait_for_selector('#reaction-zone[data-state="go"]', timeout=5000)
        page.screenshot(path=str(SHOTS / "12-mobile-reaction-go.png"))
        page.wait_for_timeout(130)
        page.click("#reaction-zone")
        # 나머지 4회
        for _ in range(4):
            page.wait_for_selector('#reaction-zone[data-state="go"]', timeout=8000)
            page.wait_for_timeout(130)
            page.click("#reaction-zone")
        page.wait_for_selector('#result-panel[data-source="api"]', timeout=8000)
        check("모바일 결과 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.wait_for_selector("#res-rank-box:not([hidden])", timeout=5000)
        contains("모바일 경쟁 문구", page.inner_text("#res-rank-line"), "현재 전체")
        check("모바일 닉네임 폼 표시", page.is_visible("#lb-form"))
        check("모바일 결과(폼·순위표) 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.fill("#lb-nickname", "모바일1")
        page.click("#lb-submit")
        page.wait_for_selector("#lb-form-done:not([hidden])", timeout=5000)
        contains("모바일 등록 완료", page.inner_text("#lb-form-done"), "모바일1")
        page.wait_for_selector("#lb-result .lb-row.is-mine", timeout=5000)
        contains("모바일 결과 순위표 닉네임", page.inner_text("#lb-result .lb-row.is-mine"), "모바일1")
        check("모바일 등록 후 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        with page.expect_download(timeout=8000) as dl2:
            page.click("#res-save")
        check("모바일 PNG 다운로드", dl2.value.suggested_filename == "play-reaction-result.png", dl2.value.suggested_filename)
        page.screenshot(path=str(SHOTS / "13-mobile-result.png"), full_page=False)

        page.click("#res-other")
        page.click('[data-play="sequence"]')
        page.click("#seq-start")
        page.wait_for_selector("#seq-board .seq-cell", timeout=5000)
        check("모바일 숫자판 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.screenshot(path=str(SHOTS / "14-mobile-sequence-board.png"))
        page.click("#btn-back")
        page.click('[data-play="memory"]')
        page.click("#mem-start")
        page.wait_for_selector("#mem-board .mem-cell.lit", timeout=3000)
        check("모바일 기억력판 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        page.screenshot(path=str(SHOTS / "15-mobile-memory-show.png"))
        check("모바일 세션 pageerror 0", len(errs) == 0, str(errs[:2]))
        ctx.close()

        # ───────────────── 9. EN 모바일 ─────────────────
        print("\n[9. EN 모바일]")
        ctx = new_context(browser, mobile=True, locale="en-US")
        page = ctx.new_page()
        errs = []
        err_hooks(page, errs)
        page.goto(base + "/en/", wait_until="load")
        eq("EN 모바일 html lang", page.evaluate("document.documentElement.lang"), "en")
        check("EN 모바일 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        eq("EN 모바일 플레이 버튼", page.inner_text('[data-play="memory"]'), "Play")
        page.screenshot(path=str(SHOTS / "16-mobile-home-en.png"))
        page.wait_for_function("!window.PlayGame.lbState.hub.loading && window.PlayGame.lbState.hub.data", timeout=5000)
        eq("EN 모바일 순위표 제목", page.inner_text("#lb-title"), "🏆 Live TOP 10 Leaderboard")
        page.locator("#leaderboard").scroll_into_view_if_needed()
        check("EN 모바일 순위표 가로 넘침 0", overflow_x(page) <= 1, f"{overflow_x(page)}px")
        check("EN 모바일 순위표 행 표시", page.locator("#lb-hub .lb-row").count() >= 1, page.locator("#lb-hub .lb-row").count())
        page.screenshot(path=str(SHOTS / "21-mobile-leaderboard-en.png"))
        check("EN 모바일 pageerror 0", len(errs) == 0, str(errs[:2]))
        ctx.close()

        browser.close()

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
