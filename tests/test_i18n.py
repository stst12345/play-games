#!/usr/bin/env python3
"""🎮 미니게임 허브 — KR/EN 정적 SEO · i18n 사전 · 광고 슬롯 정적 검사.

실행:
  python3 tests/test_i18n.py
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"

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


def load_dict():
    src = (PUBLIC / "i18n-data.js").read_text(encoding="utf-8")
    body = src[src.index("{"): src.rindex("}") + 1]
    return json.loads(body)


def strip_comments(html):
    return re.sub(r"<!--.*?-->", "", html, flags=re.S)


def strip_tags(html):
    html = strip_comments(html)
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<style\b.*?</style>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", html).strip()


def ld_json(html):
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S)
    assert m, "JSON-LD 없음"
    return json.loads(m.group(1))


def placeholders(s):
    return set(re.findall(r"\{(\w+)\}", s))


def main():
    data = load_dict()
    ko, en = data["ko"], data["en"]
    html_ko = (PUBLIC / "index.html").read_text(encoding="utf-8")
    html_en = (PUBLIC / "en" / "index.html").read_text(encoding="utf-8")
    priv_ko = (PUBLIC / "privacy.html").read_text(encoding="utf-8")
    priv_en = (PUBLIC / "en" / "privacy.html").read_text(encoding="utf-8")
    i18n_js = (PUBLIC / "i18n.js").read_text(encoding="utf-8")
    app_js = (PUBLIC / "app.js").read_text(encoding="utf-8")
    sitemap = (PUBLIC / "sitemap.xml").read_text(encoding="utf-8")
    robots = (PUBLIC / "robots.txt").read_text(encoding="utf-8")
    ads = (PUBLIC / "ads.txt").read_text(encoding="utf-8")
    headers = (PUBLIC / "_headers").read_text(encoding="utf-8")

    print("\n[1. i18n 사전 무결성]")
    check("ko 키 개수 = en 키 개수", len(ko), len(en))
    check("ko/en 키 집합 동일", sorted(set(ko) ^ set(en)), [])
    check_true("사전 150키 이상", len(ko) >= 150, f"{len(ko)}키")
    for k in ["nav.leaderboard", "lb.title", "lb.sub", "lb.resultTitle", "lb.period.all", "lb.period.today",
              "lb.loading", "lb.error", "lb.empty", "lb.mine", "lb.summary",
              "lb.rule.reaction", "lb.rule.sequence", "lb.rule.memory",
              "lb.form.label", "lb.form.placeholder", "lb.form.hint", "lb.form.submit", "lb.form.submitting", "lb.form.success",
              "lb.err.required", "lb.err.length", "lb.err.chars", "lb.err.profanity", "lb.err.notEligible",
              "lb.err.already", "lb.err.notFound", "lb.err.rate", "lb.err.server",
              "result.rankFirst", "result.rankInTop10", "result.rankOutTop10", "result.rankNotEligible"]:
        check_true(f"순위표 사전 키 {k}", k in ko and k in en)
    check_true("ko 순위표 제목", "TOP 10" in ko["lb.title"] and "순위표" in ko["lb.title"])
    check_true("en 순위표 제목", "TOP 10" in en["lb.title"] and "Leaderboard" in en["lb.title"])
    check_true("ko 1위까지 문구", "1위까지" in ko["result.rankInTop10"] and "{gap}" in ko["result.rankInTop10"])
    check_true("ko 10위까지 문구", "10위까지" in ko["result.rankOutTop10"] and "{gap}" in ko["result.rankOutTop10"])
    check_true("en 1위까지 문구", "No. 1" in en["result.rankInTop10"] and "{gap}" in en["result.rankInTop10"])
    check_true("en 10위까지 문구", "top 10" in en["result.rankOutTop10"] and "{gap}" in en["result.rankOutTop10"])
    empties = [k for k in ko if not str(ko[k]).strip() or not str(en[k]).strip()]
    check("빈 번역 없음", empties, [])
    ph_bad = [k for k in ko if placeholders(str(ko[k])) != placeholders(str(en[k]))]
    check("치환 변수 {..} ko/en 일치", ph_bad, [])
    check_true("ko 에 한글 포함", "미니게임" in ko["brand.name"])
    check_true("en 에 한글 없음", not re.search(r"[가-힣]", " ".join(en.values())))
    check_true("i18n-data.js 가 window.PLAY_I18N 에 할당", "window.PLAY_I18N = {" in (PUBLIC / "i18n-data.js").read_text(encoding="utf-8"))

    print("\n[2. HTML data-i18n 키 참조]")
    for label, html in (("KO", html_ko), ("EN", html_en)):
        keys = set(re.findall(r'\bdata-i18n="([^"]+)"', html))
        missing = sorted(k for k in keys if k not in ko)
        check(f"{label} data-i18n 키 전부 사전에 존재", missing, [])
        attr_keys = set()
        for spec in re.findall(r'\bdata-i18n-attr="([^"]+)"', html):
            for pair in spec.split(";"):
                if ":" in pair:
                    attr_keys.add(pair.split(":", 1)[1].strip())
        miss_attr = sorted(k for k in attr_keys if k not in ko)
        check(f"{label} data-i18n-attr 키 전부 사전에 존재", miss_attr, [])

    # app.js 가 t() 로 직접 찾는 동적 키
    dynamic_keys = {k for k in re.findall(r"\bt\('([^']+)'", app_js) if not k.endswith('.')}
    composed = []
    grades = {
        "reaction": ("lightning", "eagle", "good", "slow", "turtle"),
        "sequence": ("lightning", "great", "good", "slow", "turtle"),
        "memory": ("genius", "great", "good", "growing", "start"),
    }
    for game, keys in grades.items():
        composed += [f"card.{game}.title", f"card.{game}.short", f"result.{game}.label"]
        for g in keys:
            composed.append(f"grade.{game}.{g}")
    composed += [
        "unit.sec", "unit.levelValue", "hub.noBest",
        "result.top", "result.percentFast", "result.percentHigh", "result.participants", "result.playersOnly",
        "result.cardTop", "result.cardWatermark", "result.cardCta", "result.copied", "result.copyFailed",
        "reaction.idleTitle", "reaction.idleSub", "reaction.waitTitle", "reaction.waitSub",
        "reaction.goTitle", "reaction.goSub", "reaction.earlyTitle", "reaction.earlySub",
        "reaction.roundDone", "reaction.roundTime", "sequence.countdownGo",
        "memory.level", "memory.grid", "memory.watch", "memory.input", "memory.correct", "memory.wrong",
        "challenge.line", "challenge.lineNoP", "brand.name",
        "lb.loading", "lb.error", "lb.empty", "lb.mine", "lb.summary",
        "lb.form.submitting", "lb.form.success",
        "lb.err.required", "lb.err.length", "lb.err.chars", "lb.err.profanity", "lb.err.notEligible",
        "lb.err.already", "lb.err.notFound", "lb.err.rate", "lb.err.server",
        "result.rankFirst", "result.rankInTop10", "result.rankOutTop10", "result.rankNotEligible",
        "lb.rule.reaction", "lb.rule.sequence", "lb.rule.memory",
    ]
    missing_dyn = sorted(k for k in dynamic_keys | set(composed) if k not in ko)
    check("app.js 동적 t() 키 전부 사전에 존재", missing_dyn, [])

    print("\n[3. KO 정적 페이지 메타/SEO]")
    check_true("KO html lang=ko", '<html lang="ko">' in html_ko)
    check_true("KO title", f'<title data-i18n="meta.title">{ko["meta.title"]}</title>' in html_ko)
    check_true("KO description", ko["meta.desc"] in html_ko)
    check_true("KO keywords", ko["meta.keywords"] in html_ko)
    check_true("KO canonical", '<link rel="canonical" href="https://play.1yeol.com/"' in html_ko)
    check_true("KO robots meta", '<meta name="robots" content="index,follow,max-image-preview:large">' in html_ko)
    check_true("KO adsense account meta", '<meta name="google-adsense-account" content="ca-pub-3132562341790872">' in html_ko)
    check_true("KO og:image", '<meta property="og:image" content="https://play.1yeol.com/og-image.png">' in html_ko)
    check_true("KO og:image 크기", 'og:image:width" content="1200"' in html_ko and 'og:image:height" content="630"' in html_ko)
    check_true("KO twitter card", '<meta name="twitter:card" content="summary_large_image">' in html_ko)
    check_true("KO favicon", 'rel="icon"' in html_ko)

    for label, html in (("KO", html_ko), ("EN", html_en)):
        check_true(f"{label} hreflang ko", '<link rel="alternate" hreflang="ko" href="https://play.1yeol.com/">' in html)
        check_true(f"{label} hreflang en", '<link rel="alternate" hreflang="en" href="https://play.1yeol.com/en/">' in html)
        check_true(f"{label} hreflang x-default", '<link rel="alternate" hreflang="x-default" href="https://play.1yeol.com/">' in html)

    print("\n[4. EN 정적 페이지]")
    check_true("EN html lang=en", '<html lang="en">' in html_en)
    check_true("EN title = en 사전", f'<title data-i18n="meta.title">{en["meta.title"]}</title>' in html_en)
    check_true("EN description", en["meta.desc"] in html_en.replace("&amp;", "&") or en["meta.desc"].replace("&", "&amp;") in html_en)
    check_true("EN canonical", 'href="https://play.1yeol.com/en/" data-i18n-attr="href:meta.canonical"' in html_en)
    check_true("EN og:url", 'content="https://play.1yeol.com/en/" data-i18n-attr="content:meta.ogUrl"' in html_en)
    check_true("EN og:locale", 'content="en_US" data-i18n-attr="content:meta.ogLocale"' in html_en)
    check_true("EN h1 = en hero.title", f'<h1 data-i18n="hero.title">{en["hero.title"]}</h1>' in html_en)
    check_true("EN privacy 링크", 'href="/en/privacy"' in html_en)
    check_true("EN 애셋 절대경로", 'href="/style.css' in html_en and 'src="/i18n-data.js' in html_en and 'src="/i18n.js' in html_en and 'src="/app.js' in html_en)

    print("\n[4-1. 정적 자산 캐시 버스팅]")
    asset_ver = "20261220c"
    for label, html, lead in (("KO", html_ko, ""), ("EN", html_en, "/")):
        for asset in ("style.css", "i18n-data.js", "i18n.js", "app.js"):
            attr = "href" if asset == "style.css" else "src"
            frag = f'{attr}="{lead}{asset}?v={asset_ver}"'
            check_true(f"{label} {asset} ?v={asset_ver}", frag in html)
        bare = re.findall(
            r'(?:href|src)="' + re.escape(lead) + r'(?:style\.css|i18n-data\.js|i18n\.js|app\.js)(?:\?v=(?!' + asset_ver + r')[^"]*)?"',
            html,
        )
        check(f"{label} 버전 없는/구버전 자산 참조 없음", bare, [])
    en_visible = strip_tags(html_en)
    check_true("EN 본문에 한글 없음", not re.search(r"[가-힣]", en_visible))
    check_true("EN 본문 영어 포함", "Three brain & reaction mini games" in en_visible or "Three brain &amp; reaction mini games" in en_visible or "Three brain" in en_visible)

    print("\n[5. JSON-LD]")
    for label, html, lang_expected, base in (
        ("KO", html_ko, "ko-KR", "https://play.1yeol.com/"),
        ("EN", html_en, "en", "https://play.1yeol.com/en/"),
    ):
        ld = ld_json(html)
        types = [n["@type"] for n in ld["@graph"]]
        check(f"{label} JSON-LD 그래프", types, ["WebApplication", "FAQPage"])
        app = ld["@graph"][0]
        check(f"{label} inLanguage", app["inLanguage"], lang_expected)
        check(f"{label} url", app["url"], base)
        check(f"{label} WebApplication name", app["name"], (en if label == "EN" else ko)["ld.name"])
        check(f"{label} featureList 6개", len(app["featureList"]), 6)
        check(f"{label} offers price 0", app["offers"]["price"], "0")
        faq = ld["@graph"][1]
        check(f"{label} FAQ 6개", len(faq["mainEntity"]), 6)
        table = en if label == "EN" else ko
        check(f"{label} FAQ 첫 질문 일치", faq["mainEntity"][0]["name"], table["faq.q1"])
        check(f"{label} FAQ 첫 답변 일치", faq["mainEntity"][0]["acceptedAnswer"]["text"], table["faq.a1"])

    print("\n[6. 애드센스 3슬롯]")
    for label, html in (("KO", html_ko), ("EN", html_en)):
        slots = re.findall(r'data-ad-slot="(\d+)"', html)
        check(f"{label} 슬롯 3개", len(slots), 3)
        check(f"{label} 슬롯 ID", slots, ["1126050140", "7499886808", "9906044944"])
        check(f"{label} 슬롯 중복 없음", len(set(slots)), 3)
        check(f"{label} adsbygoogle.js 로더 1회", html.count("pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-3132562341790872"), 1)
        check(label + " push({}) 3회", html.count("(adsbygoogle = window.adsbygoogle || []).push({});"), 3)
        check(f"{label} ad-client 3회", html.count('data-ad-client="ca-pub-3132562341790872"'), 3)
        check_true(f"{label} 상단 auto+full-width", bool(re.search(r'data-ad-slot="1126050140" data-ad-format="auto"\s+data-full-width-responsive="true"', html)))
        check_true(f"{label} 중간 in-article+fluid", bool(re.search(r'data-ad-layout="in-article" data-ad-format="fluid"[\s\S]{0,120}data-ad-slot="7499886808"', html)))
        check_true(f"{label} 하단 autorelaxed", bool(re.search(r'data-ad-format="autorelaxed"[\s\S]{0,120}data-ad-slot="9906044944"', html)))
        check_true(f"{label} 광고 3곳 aria-label", html.count('data-i18n-attr="aria-label:a11y.adArea"') == 3)

    print("\n[6b. 실시간 TOP 10 순위표 UI (KR/EN 정적)")
    for label, html in (("KO", html_ko), ("EN", html_en)):
        check(f"{label} 순위표 섹션", html.count('id="leaderboard"'), 1)
        check(f"{label} 허브 순위표 위젯", html.count('id="lb-hub"'), 1)
        check(f"{label} 결과 순위표 위젯", html.count('id="lb-result"'), 1)
        check(f"{label} 순위표 위젯 2개", html.count('class="lb-widget'), 2)
        check(f"{label} 게임 탭 3개×2", html.count('data-lb-game="reaction"') + html.count('data-lb-game="sequence"') + html.count('data-lb-game="memory"'), 6)
        check(f"{label} 기간 탭 전체/오늘 ×2", html.count('data-lb-period="all"') + html.count('data-lb-period="today"'), 4)
        check(f"{label} 탭 role=tab", html.count('role="tab"'), 10)
        check(f"{label} 닉네임 폼", html.count('id="lb-form"'), 1)
        check_true(f"{label} 닉네임 입력 maxlength 12", 'id="lb-nickname"' in html and 'maxlength="12"' in html)
        check_true(f"{label} 순위표에 기록 올리기 버튼", 'id="lb-submit"' in html)
        check_true(f"{label} 경쟁 문구 자리", 'id="res-rank-box"' in html and 'id="res-rank-line"' in html)
        check_true(f"{label} 등록 완료 문구 자리", 'id="lb-form-done"' in html)
        check_true(f"{label} 폼 숨김 기본", 'id="lb-form" hidden' in html and 'id="res-rank-box" hidden' in html)
        check_true(f"{label} 빈 목록/상태 자리", html.count('class="lb-list"') == 2 and html.count('class="lb-status"') == 2)
        check_true(f"{label} 순위표 nav 링크", 'href="#leaderboard"' in html)
    check_true("EN 순위표 제목 정적 번역", "Live TOP 10 Leaderboard" in html_en)
    check_true("EN 기간 탭 번역", ">All time<" in html_en and ">Today<" in html_en)
    check_true("EN 등록 버튼 번역", "Post to leaderboard" in html_en)
    check_true("EN 폼 라벨 번역", "Leave a nickname to join the leaderboard" in html_en)
    check_true("EN placeholder 번역", 'placeholder="Nickname (2–12 characters)"' in html_en)
    check_true("EN 닉네임 힌트 번역", "once per play" in html_en)
    check_true("KO 순위표 제목", "실시간 TOP 10 순위표" in html_ko)
    check_true("KO 안내 문구", "닉네임을 남기면 게임별 TOP 10에" in html_ko)

    print("\n[7. 사이트맵 · robots · ads.txt · _headers · 개인정보]")
    check_true("KO privacy 닉네임 고지", "순위표 닉네임(선택)" in priv_ko and "play_mine_v1" in priv_ko)
    check_true("EN privacy nickname notice", "Leaderboard nickname (optional)" in priv_en and "play_mine_v1" in priv_en)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9", "xhtml": "http://www.w3.org/1999/xhtml"}
    root = ET.fromstring(sitemap)
    urls = root.findall("sm:url", ns)
    check("sitemap URL 4개", len(urls), 4)
    locs = [u.find("sm:loc", ns).text for u in urls]
    check("sitemap loc", locs, [
        "https://play.1yeol.com/", "https://play.1yeol.com/en/",
        "https://play.1yeol.com/privacy", "https://play.1yeol.com/en/privacy",
    ])
    for i, u in enumerate(urls):
        links = u.findall("xhtml:link", ns)
        check(f"sitemap URL {i+1} alternate 3개", len(links), 3)
        hl = {l.get("hreflang"): l.get("href") for l in links}
        check(f"sitemap URL {i+1} hreflang", hl.get("ko"), "https://play.1yeol.com/" if i < 2 else "https://play.1yeol.com/privacy")
        check(f"sitemap URL {i+1} en", hl.get("en"), "https://play.1yeol.com/en/" if i < 2 else "https://play.1yeol.com/en/privacy")
    check_true("sitemap lastmod", "<lastmod>2026-12-20</lastmod>" in sitemap)

    check_true("robots Sitemap", "Sitemap: https://play.1yeol.com/sitemap.xml" in robots)
    check_true("robots Allow /", "Allow: /" in robots and "Disallow: /api/" in robots)
    check_true("ads.txt 게시자", ads.strip().startswith("google.com, pub-3132562341790872, DIRECT"))
    check_true("_headers 보안 헤더", "X-Content-Type-Options: nosniff" in headers and "X-Frame-Options: DENY" in headers)
    check_true("_headers API no-store", "/api/*" in headers and "no-store" in headers)

    for label, html, lang, canon, alt in (
        ("KO privacy", priv_ko, "ko", "https://play.1yeol.com/privacy", "/en/privacy"),
        ("EN privacy", priv_en, "en", "https://play.1yeol.com/en/privacy", "/privacy"),
    ):
        check_true(f"{label} lang", f'<html lang="{lang}">' in html)
        check_true(f"{label} canonical", f'<link rel="canonical" href="{canon}">' in html)
        check_true(f"{label} hreflang 3종", 'hreflang="ko"' in html and 'hreflang="en"' in html and 'hreflang="x-default"' in html)
        check_true(f"{label} 언어 전환 링크", f'href="{alt}"' in html)
        check_true(f"{label} 개인정보 문구", ("개인정보" in html) if lang == "ko" else ("Privacy" in html))
        check_true(f"{label} 광고/쿠키 고지", "AdSense" in html)
    check_true("KO privacy 한글 본문", "수집하는 정보" in priv_ko)
    check_true("EN privacy 영문 본문", "What we collect" in priv_en and not re.search(r"[가-힣]", strip_tags(priv_en).replace("한국어", "")))

    print("\n[8. i18n 런타임 스크립트]")
    check_true("i18n.js 가 /en 경로 감지", "/^\\/en(\\/|\\.html|$)/i" in i18n_js)
    check_true("i18n.js navigator.language 감지", "navigator.languages" in i18n_js and "navigator.language" in i18n_js)
    check_true("i18n.js localStorage 키 play_lang", "STORAGE_KEY = 'play_lang'" in i18n_js)
    check_true("i18n.js play:langchange 이벤트", "'play:langchange'" in i18n_js)
    check_true("i18n.js window.PlayI18N 노출", "window.PlayI18N = {" in i18n_js)
    check_true("i18n.js ?lang 쿼리", "URLSearchParams(location.search).get('lang')" in i18n_js)
    check_true("app.js 가 play:langchange 구독", "document.addEventListener('play:langchange', onLangChange)" in app_js)
    check_true("index.html 상단 KR/EN 토글", 'data-lang="ko"' in html_ko and 'data-lang="en"' in html_ko and 'class="lang-switch"' in html_ko)

    print("\n[9. build_en 최신성 (--check)]")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_en.py"), "--check"], capture_output=True, text=True)
    check("build_en --check 종료코드", r.returncode, 0)
    check_true("build_en --check 메시지", "OK" in r.stdout, r.stdout.strip())

    if fails:
        print(f"\n❌ FAIL {len(fails)}건 / PASS {passes}건")
        for f in fails:
            print("  -", f)
        sys.exit(1)
    print(f"\n✅ 전체 {passes}건 통과")


if __name__ == "__main__":
    main()
