#!/usr/bin/env python3
"""en/index.html 정적 영어 페이지 생성기 (+ ko index.html JSON-LD 동기화).

i18n-data.js(window.PLAY_I18N)의 en 사전을 index.html 의 data-i18n / data-i18n-attr 위치에 적용해
정적 영어 HTML을 만든다. (런타임 전환은 i18n.js 가 같은 사전으로 처리한다.)

사용:
  python3 tools/build_en.py          # en/index.html 생성 + ko JSON-LD 갱신
  python3 tools/build_en.py --check  # 저장된 en/ 페이지가 최신인지 확인
"""
from __future__ import annotations

import html as htmllib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
DATA = PUBLIC / "i18n-data.js"
OUT = PUBLIC / "en" / "index.html"


def load_dict():
    src = DATA.read_text(encoding="utf-8")
    body = src[src.index("{"): src.rindex("}") + 1]
    data = json.loads(body)
    ko_keys, en_keys = set(data["ko"]), set(data["en"])
    assert ko_keys == en_keys, f"ko/en 키가 다릅니다: {sorted(ko_keys ^ en_keys)}"
    return data


def strip_html(s):
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]*>", "", s)
    s = (s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
          .replace("&quot;", '"').replace("&#39;", "'"))
    return re.sub(r"\s+", " ", s).strip()


def build_ld(table, lang):
    en = lang == "en"
    base = "https://play.1yeol.com/en/" if en else "https://play.1yeol.com/"
    qa = []
    for i in range(1, 7):
        qa.append({
            "@type": "Question",
            "name": strip_html(table[f"faq.q{i}"]),
            "acceptedAnswer": {"@type": "Answer", "text": strip_html(table[f"faq.a{i}"])},
        })
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebApplication",
                "@id": base + "#app",
                "name": table["ld.name"],
                "url": base,
                "applicationCategory": "GameApplication",
                "applicationSubCategory": table["ld.subCategory"],
                "operatingSystem": "Web",
                "inLanguage": "en" if en else "ko-KR",
                "browserRequirements": table["ld.browserReq"],
                "datePublished": "2026-12-20",
                "dateModified": "2026-12-20",
                "description": table["ld.description"],
                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD" if en else "KRW"},
                "featureList": [table[f"ld.feature{i}"] for i in range(1, 7)],
            },
            {"@type": "FAQPage", "@id": base + "#faq", "mainEntity": qa},
        ],
    }


ELEM_RE = re.compile(
    r'<([a-zA-Z][a-zA-Z0-9]*)([^>]*\bdata-i18n="([^"]+)"[^>]*)>(.*?)</\1>', re.S
)
ATTR_ELEM_RE = re.compile(r'<[a-zA-Z][^>]*\bdata-i18n-attr="[^"]*"[^>]*>')


def apply_translations(src, table, lang):
    src = re.sub(r'(<html\b[^>]*\blang=")[^"]*(")', r'\g<1>' + lang + r'\g<2>', src, count=1)

    def elem_repl(m):
        tag, attrs, key, _inner = m.groups()
        if key not in table:
            raise KeyError(f"missing {lang} key: {key}")
        return f"<{tag}{attrs}>{table[key]}</{tag}>"

    src = ELEM_RE.sub(elem_repl, src)

    def attr_repl(m):
        tag = m.group(0)
        spec = re.search(r'data-i18n-attr="([^"]*)"', tag).group(1)
        for pair in spec.split(";"):
            if ":" not in pair:
                continue
            attr, key = [p.strip() for p in pair.split(":", 1)]
            if key not in table:
                raise KeyError(f"missing {lang} key: {key}")
            val = htmllib.escape(table[key], quote=True)
            pat = re.compile(r'(\b' + re.escape(attr) + r'=")[^"]*(")')
            if pat.search(tag):
                tag = pat.sub(lambda mm: mm.group(1) + val + mm.group(2), tag, count=1)
            else:
                tag = tag[:-1].rstrip("/") + f' {attr}="{val}">'
        return tag

    src = ATTR_ELEM_RE.sub(attr_repl, src)
    return src


def absolutize_assets(src):
    repls = [
        ('<link rel="stylesheet" href="style.css', '<link rel="stylesheet" href="/style.css'),
        ('<script src="i18n-data.js"', '<script src="/i18n-data.js"'),
        ('<script src="i18n.js"', '<script src="/i18n.js"'),
        ('<script src="app.js', '<script src="/app.js'),
    ]
    for a, b in repls:
        src = src.replace(a, b)
    return src


def inject_ld(src, ld):
    text = json.dumps(ld, ensure_ascii=False, indent=2)
    src, n = re.subn(
        r'(<script type="application/ld\+json">)(.*?)(</script>)',
        lambda m: m.group(1) + "\n" + text + "\n" + m.group(3),
        src, count=1, flags=re.S,
    )
    assert n == 1, "JSON-LD block not found"
    return src


def build_outputs(data):
    src = (PUBLIC / "index.html").read_text(encoding="utf-8")
    en_html = apply_translations(src, data["en"], "en")
    en_html = absolutize_assets(en_html)
    en_html = inject_ld(en_html, build_ld(data["en"], "en"))
    ko_html = inject_ld(src, build_ld(data["ko"], "ko"))
    return ko_html, en_html


def main():
    check = "--check" in sys.argv
    data = load_dict()
    ko_html, en_html = build_outputs(data)
    ko_path = PUBLIC / "index.html"
    if check:
        bad = []
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != en_html:
            bad.append("public/en/index.html")
        if ko_path.read_text(encoding="utf-8") != ko_html:
            bad.append("public/index.html (JSON-LD)")
        if bad:
            print("오래된 페이지:", ", ".join(bad))
            sys.exit(1)
        print("en/ 페이지 · ko JSON-LD 최신 상태 확인 OK")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(en_html, encoding="utf-8")
    ko_path.write_text(ko_html, encoding="utf-8")
    print("wrote public/en/index.html", f"({len(en_html):,} bytes)")
    print("wrote public/index.html (JSON-LD synced)")


if __name__ == "__main__":
    main()
