/* play.1yeol.com — 언어 결정 · UI 문구 전환 · 검색엔진 메타 갱신 (의존성 없음, 외부 요청 0건)
 * 우선순위: 1) URL 쿼리 ?lang=ko|en, 경로 /en   2) localStorage(play_lang)   3) navigator.language
 *        (navigator.language 가 ko 로 시작하지 않으면 기본 en)
 */
(function () {
  'use strict';

  var DICT = window.PLAY_I18N || { ko: {}, en: {} };
  var STORAGE_KEY = 'play_lang';
  var current = 'ko';

  function normalizeCode(v) {
    v = String(v == null ? '' : v).trim().toLowerCase();
    if (v === 'en' || v === 'en-us' || v === 'en-gb' || v === 'english') return 'en';
    if (v === 'ko' || v === 'kr' || v === 'ko-kr' || v === 'korean') return 'ko';
    return '';
  }

  function detectLang() {
    try {
      var q = normalizeCode(new URLSearchParams(location.search).get('lang'));
      if (q) return q;
    } catch (e) { /* 구형 브라우저 */ }
    if (/^\/en(\/|\.html|$)/i.test(location.pathname)) return 'en';
    try {
      var saved = normalizeCode(localStorage.getItem(STORAGE_KEY));
      if (saved) return saved;
    } catch (e) { /* 저장소 차단 */ }
    var nav = (navigator.languages && navigator.languages[0]) || navigator.language || '';
    return /^ko(\b|-|_|$)/i.test(nav) ? 'ko' : 'en';
  }

  function tableFor(lang) {
    return DICT[lang] || DICT.ko || {};
  }

  function t(key, vars) {
    var table = tableFor(current);
    var s = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : (DICT.ko ? DICT.ko[key] : undefined);
    if (s == null) s = key;
    if (typeof s === 'string' && vars) {
      s = s.replace(/\{(\w+)\}/g, function (m, k) {
        return vars[k] != null ? String(vars[k]) : m;
      });
    }
    return s;
  }

  function getLang() { return current; }
  function localeTag() { return current === 'en' ? 'en-US' : 'ko-KR'; }

  function stripHtml(s) {
    return String(s == null ? '' : s)
      .replace(/<br\s*\/?>/gi, ' ')
      .replace(/<[^>]*>/g, '')
      .replace(/&amp;/g, '&')
      .replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/\s+/g, ' ')
      .trim();
  }

  function buildLd(lang) {
    var table = tableFor(lang);
    function g(k) { return table[k] != null ? table[k] : ''; }
    var en = lang === 'en';
    var base = en ? 'https://play.1yeol.com/en/' : 'https://play.1yeol.com/';
    var qa = [];
    for (var i = 1; i <= 6; i++) {
      qa.push({
        '@type': 'Question',
        'name': stripHtml(g('faq.q' + i)),
        'acceptedAnswer': { '@type': 'Answer', 'text': stripHtml(g('faq.a' + i)) }
      });
    }
    var features = [];
    for (var j = 1; j <= 6; j++) features.push(g('ld.feature' + j));
    return {
      '@context': 'https://schema.org',
      '@graph': [
        {
          '@type': 'WebApplication',
          '@id': base + '#app',
          'name': g('ld.name'),
          'url': base,
          'applicationCategory': 'GameApplication',
          'applicationSubCategory': g('ld.subCategory'),
          'operatingSystem': 'Web',
          'inLanguage': en ? 'en' : 'ko-KR',
          'browserRequirements': g('ld.browserReq'),
          'datePublished': '2026-12-20',
          'dateModified': '2026-12-20',
          'description': g('ld.description'),
          'offers': { '@type': 'Offer', 'price': '0', 'priceCurrency': en ? 'USD' : 'KRW' },
          'featureList': features
        },
        {
          '@type': 'FAQPage',
          '@id': base + '#faq',
          'mainEntity': qa
        }
      ]
    };
  }

  function updateToggle() {
    var buttons = document.querySelectorAll('.lang-switch [data-lang]');
    Array.prototype.forEach.call(buttons, function (b) {
      var on = b.getAttribute('data-lang') === current;
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.classList.toggle('is-on', on);
    });
  }

  function apply() {
    var html = document.documentElement;
    html.setAttribute('lang', current === 'en' ? 'en' : 'ko');
    html.setAttribute('data-lang', current);

    var titleEl = document.querySelector('title');
    if (titleEl) {
      var tk = titleEl.getAttribute('data-i18n') || 'meta.title';
      document.title = t(tk);
    }

    Array.prototype.forEach.call(document.querySelectorAll('[data-i18n]'), function (el) {
      if (el.tagName === 'TITLE') { el.textContent = t(el.getAttribute('data-i18n')); return; }
      el.innerHTML = t(el.getAttribute('data-i18n'));
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-i18n-attr]'), function (el) {
      var spec = el.getAttribute('data-i18n-attr') || '';
      spec.split(';').forEach(function (pair) {
        var i = pair.indexOf(':');
        if (i < 0) return;
        var attr = pair.slice(0, i).trim();
        var key = pair.slice(i + 1).trim();
        if (attr && key) el.setAttribute(attr, t(key));
      });
    });

    var ldEl = document.querySelector('script[type="application/ld+json"]');
    if (ldEl) ldEl.textContent = '\n' + JSON.stringify(buildLd(current), null, 2) + '\n';

    updateToggle();
  }

  function syncUrl() {
    var page = (document.body && document.body.getAttribute('data-page')) || 'home';
    var target;
    if (page === 'privacy') target = current === 'en' ? '/en/privacy' : '/privacy';
    else target = current === 'en' ? '/en/' : '/';
    var hash = location.hash || '';
    if (location.pathname === target && !location.search) return;
    try { history.pushState({ lang: current }, '', target + hash); } catch (e) { /* file:// 등 */ }
  }

  function setLang(lang, opts) {
    opts = opts || {};
    var next = normalizeCode(lang) || 'ko';
    var changed = next !== current;
    current = next;
    if (opts.persist) {
      try { localStorage.setItem(STORAGE_KEY, current); } catch (e) { /* 저장소 차단 */ }
    }
    apply();
    if (opts.updateUrl) syncUrl();
    if (changed || opts.force) {
      try {
        document.dispatchEvent(new CustomEvent('play:langchange', { detail: { lang: current } }));
      } catch (e) {
        var ev = document.createEvent('Event');
        ev.initEvent('play:langchange', true, true);
        document.dispatchEvent(ev);
      }
    }
  }

  function bindToggle() {
    document.addEventListener('click', function (e) {
      var target = e.target;
      var btn = null;
      while (target && target !== document) {
        if (target.getAttribute && target.getAttribute('data-lang') && target.closest && target.closest('.lang-switch')) {
          btn = target; break;
        }
        target = target.parentNode;
      }
      if (!btn) return;
      var lang = normalizeCode(btn.getAttribute('data-lang'));
      if (!lang || lang === current) return;
      setLang(lang, { persist: true, updateUrl: true, force: true });
    });
  }

  current = detectLang();
  bindToggle();

  function boot() {
    apply();
    if (window.PLAY_I18N_APPLIED !== true) window.PLAY_I18N_APPLIED = true;
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.PlayI18N = {
    STORAGE_KEY: STORAGE_KEY,
    getLang: getLang,
    setLang: setLang,
    detectLang: detectLang,
    t: t,
    apply: apply,
    localeTag: localeTag,
    buildLd: buildLd,
    stripHtml: stripHtml,
    strings: DICT
  };
})();
