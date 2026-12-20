/* play.1yeol.com — 미니게임 허브 (반응속도 · 1~25 숫자 순서 터치 · 기억력 패턴)
 * 의존성 없음. window.PlayCore(순수 함수) + window.PlayGame(화면 제어) 를 노출한다.
 * 점수는 POST /api/scores 로 익명 통계 저장을 시도하고, 서버 장애 시 내장 기준 분포로 폴백한다.
 */
(function () {
  'use strict';

  var siteUrl = 'https://play.1yeol.com';
  var BEST_KEY = 'play_best_v1';
  var EMOJI = { reaction: '⚡', sequence: '🔢', memory: '🧠' };

  function t(key, vars) {
    return window.PlayI18N ? window.PlayI18N.t(key, vars) : key;
  }
  function $(id) { return document.getElementById(id); }
  function now() { return (window.performance && performance.now) ? performance.now() : Date.now(); }

  // 테스트에서 window.PLAY_TIMING 을 미리 지정하면 그 값을 쓴다.
  var TIMING = window.PLAY_TIMING = window.PLAY_TIMING || {};
  function timing(key, fallback) {
    var v = Number(TIMING[key]);
    return (isFinite(v) && v >= 0) ? v : fallback;
  }

  // ───────────────────────────── 순수 핵심 로직 ─────────────────────────────

  var GAMES = {
    reaction: { lowerBetter: true, min: 50, max: 60000, decimals: 0 },
    sequence: { lowerBetter: true, min: 0.5, max: 3600, decimals: 2 },
    memory: { lowerBetter: false, min: 0, max: 30, decimals: 0 }
  };

  // ── 실시간 TOP 10 순위표 규칙 (functions/api/[[path]].js · local_server.py 와 동일) ──
  var LEADERBOARD_RULES = {
    reaction: { min: 100, max: null },   // 100ms 이상만 등재 (매크로·비정상 차단)
    sequence: { min: 3.0, max: null },   // 3.0초 이상만 등재
    memory: { min: 1, max: 25 }          // 레벨 1~25 만 등재
  };
  var NICKNAME_MIN = 2;
  var NICKNAME_MAX = 12;
  var MINE_KEY = 'play_mine_v1';
  var NICKNAME_PROFANITY = [
    '시발', '씨발', '씨팔', '시팔', '개새끼', '새끼', '병신', '지랄', '좆', '좆같', '엿먹',
    '미친놈', '미친년', '개년', '개놈', '니미', '엠창', '창녀', '걸레', '똥개', '꺼져',
    '죽어라', 'ㅅㅂ', 'ㅂㅅ', 'ㅈㄴ', '야동', '섹스', '자위', '강간', '성폭행',
    'fuck', 'shit', 'bitch', 'asshole', 'bastard', 'cunt', 'dick', 'cock', 'pussy',
    'whore', 'slut', 'nigger', 'nigga', 'faggot', 'porn', 'penis', 'vagina', 'boobs', 'motherf'
  ];

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
  function normalizeNickname(raw) {
    if (typeof raw !== 'string') return '';
    return raw.replace(/\s+/g, ' ').trim();
  }
  function isAllowedNicknameChar(ch) {
    var cp = ch.codePointAt(0);
    if (cp >= 0xAC00 && cp <= 0xD7A3) return true;
    if (cp >= 0x3131 && cp <= 0x318E) return true;
    if (cp >= 0x1100 && cp <= 0x11FF) return true;
    if (cp >= 65 && cp <= 90) return true;
    if (cp >= 97 && cp <= 122) return true;
    if (cp >= 48 && cp <= 57) return true;
    return cp === 32 || cp === 95 || cp === 45;
  }
  function validateNickname(raw) {
    if (typeof raw !== 'string') {
      return { code: 'validation', field: 'nickname', reason: 'required', message: '닉네임을 입력해 주세요.' };
    }
    var nick = normalizeNickname(raw);
    if (!nick) {
      return { code: 'validation', field: 'nickname', reason: 'required', message: '닉네임을 입력해 주세요.' };
    }
    var chars = Array.from ? Array.from(nick) : nick.split('');
    if (chars.length < NICKNAME_MIN || chars.length > NICKNAME_MAX) {
      return { code: 'validation', field: 'nickname', reason: 'length', message: '닉네임은 2~12자로 입력해 주세요.' };
    }
    for (var i = 0; i < chars.length; i += 1) {
      if (!isAllowedNicknameChar(chars[i])) {
        return { code: 'validation', field: 'nickname', reason: 'chars', message: '닉네임에는 한글, 영문, 숫자, 공백, _, - 만 사용할 수 있어요.' };
      }
    }
    var compact = nick.toLowerCase().replace(/[\s_-]+/g, '');
    for (var j = 0; j < NICKNAME_PROFANITY.length; j += 1) {
      if (compact.indexOf(NICKNAME_PROFANITY[j]) >= 0) {
        return { code: 'validation', field: 'nickname', reason: 'profanity', message: '닉네임에 사용할 수 없는 단어가 들어 있어요.' };
      }
    }
    return { code: 'ok', data: { nickname: escapeHtml(nick) } };
  }
  function isLeaderboardEligible(game, value) {
    var rule = LEADERBOARD_RULES[game];
    if (!rule) return false;
    var v = Number(value);
    if (!isFinite(v)) return false;
    if (rule.min !== null && rule.min !== undefined && v < rule.min) return false;
    if (rule.max !== null && rule.max !== undefined && v > rule.max) return false;
    return true;
  }
  function formatLbDate(iso, period) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    var k = new Date(d.getTime() + 9 * 3600 * 1000);
    var mm = k.getUTCMonth() + 1, dd = k.getUTCDate();
    var hh = k.getUTCHours(), mi = k.getUTCMinutes();
    if (period === 'today') return (hh < 10 ? '0' : '') + hh + ':' + (mi < 10 ? '0' : '') + mi;
    return mm + '/' + dd;
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function roundTo(v, d) {
    var p = Math.pow(10, d || 0);
    return Math.round(v * p) / p;
  }
  function mean(arr) {
    if (!arr || !arr.length) return 0;
    var s = 0;
    for (var i = 0; i < arr.length; i += 1) s += Number(arr[i]) || 0;
    return s / arr.length;
  }
  function isValidValue(game, value) {
    var g = GAMES[game];
    return !!g && typeof value === 'number' && isFinite(value) && value >= g.min && value <= g.max;
  }

  function shuffle(list, rng) {
    var out = list.slice();
    var r = rng || Math.random;
    for (var i = out.length - 1; i > 0; i -= 1) {
      var j = Math.floor(r() * (i + 1));
      var tmp = out[i]; out[i] = out[j]; out[j] = tmp;
    }
    return out;
  }
  function makeBoard(rng) {
    var a = [];
    for (var i = 1; i <= 25; i += 1) a.push(i);
    return shuffle(a, rng);
  }

  function gridSizeForLevel(level) {
    if (level <= 2) return 3;
    if (level <= 4) return 4;
    return 5;
  }
  function cellsForLevel(level, grid) {
    var g = grid || gridSizeForLevel(level);
    return Math.max(2, Math.min(level + 2, g * g - 3));
  }
  function memoryShowMs(level, grid) {
    var g = grid || gridSizeForLevel(level);
    return timing('memoryBaseMs', 700) + timing('memoryPerCellMs', 300) * cellsForLevel(level, g);
  }

  // 등급 (게임별 5단계)
  function gradeReaction(ms) {
    if (ms <= 200) return 'lightning';
    if (ms <= 240) return 'eagle';
    if (ms <= 290) return 'good';
    if (ms <= 350) return 'slow';
    return 'turtle';
  }
  function gradeSequence(sec) {
    if (sec <= 15) return 'lightning';
    if (sec <= 22) return 'great';
    if (sec <= 30) return 'good';
    if (sec <= 45) return 'slow';
    return 'turtle';
  }
  function gradeMemory(level) {
    if (level >= 8) return 'genius';
    if (level >= 6) return 'great';
    if (level >= 4) return 'good';
    if (level >= 2) return 'growing';
    return 'start';
  }
  function gradeFor(game, value) {
    if (game === 'reaction') return gradeReaction(value);
    if (game === 'sequence') return gradeSequence(value);
    if (game === 'memory') return gradeMemory(value);
    return 'good';
  }

  // 표준정규 누적분포 (Abramowitz & Stegun 근사)
  function normalCdf(z) {
    var x = Math.abs(z);
    var tt = 1 / (1 + 0.2316419 * x);
    var d = 0.3989423 * Math.exp(-x * x / 2);
    var p = d * tt * (0.3193815 + tt * (-0.3565638 + tt * (1.781478 + tt * (-1.821256 + tt * 1.330274))));
    return z > 0 ? 1 - p : p;
  }

  // 내장 기준 분포: 이 값보다 "나음" 비율(0~100)
  //  reaction: 정규분포 평균 273ms, 표준편차 50ms
  //  sequence: 로그정규분포 중앙값 25초, 시그마 0.35
  //  memory:   로지스틱 곡선 중심 레벨 5, 기울기 0.9
  function baselinePercentile(game, value) {
    var v = Number(value);
    if (!isFinite(v)) return 50;
    var p = 50;
    if (game === 'reaction') p = 100 * (1 - normalCdf((v - 273) / 50));
    else if (game === 'sequence') p = 100 * (1 - normalCdf(Math.log(Math.max(v, 0.1) / 25) / 0.35));
    else if (game === 'memory') p = 100 / (1 + Math.exp(-(v - 5) * 0.9));
    return clamp(p, 0.5, 99.5);
  }

  // 내장 기준 분포(가중치 weight=200명)와 실제 저장 점수(beaten명에게 이김 / storedCount명)를 합친 백분위
  function blendedPercentile(baseP, beaten, storedCount, weight) {
    var w = (weight == null) ? 200 : weight;
    var n = Math.max(0, Number(storedCount) || 0);
    var b = clamp(Number(beaten) || 0, 0, n);
    if (n <= 0) return clamp(baseP, 0.5, 99.5);
    return clamp((baseP * w + b * 100) / (w + n), 0.5, 99.5);
  }

  function topFromPercentile(percentile) {
    return clamp(Math.round(100 - percentile), 1, 99);
  }

  function formatScore(game, value) {
    var v = Number(value);
    if (game === 'reaction') return Math.round(v) + 'ms';
    if (game === 'sequence') return v.toFixed(2) + t('unit.sec');
    if (game === 'memory') return t('unit.levelValue', { n: Math.round(v) });
    return String(v);
  }

  function buildShareUrl(game, score, top) {
    var en = window.PlayI18N && window.PlayI18N.getLang() === 'en';
    var path = en ? '/en/' : '/';
    var url = siteUrl + path + '?game=' + encodeURIComponent(game) + '&score=' + encodeURIComponent(score);
    if (top != null) url += '&p=' + encodeURIComponent(top);
    return url + '&v=1';
  }

  function parseShareQuery(search) {
    var s = String(search || '');
    if (s.charAt(0) === '?') s = s.slice(1);
    var map = {};
    s.split('&').forEach(function (pair) {
      if (!pair) return;
      var i = pair.indexOf('=');
      var k = i < 0 ? pair : pair.slice(0, i);
      var v = i < 0 ? '' : pair.slice(i + 1);
      try {
        k = decodeURIComponent(k.replace(/\+/g, ' '));
        v = decodeURIComponent(v.replace(/\+/g, ' '));
      } catch (e) { /* 잘못된 인코딩 무시 */ }
      if (!Object.prototype.hasOwnProperty.call(map, k)) map[k] = v;
    });
    var game = map.game;
    if (!GAMES[game]) return null;
    if (map.score === undefined || map.score === '') return null;
    var score = Number(map.score);
    if (!isValidValue(game, score)) return null;
    var top = (map.p === undefined || map.p === '') ? null : Number(map.p);
    if (top !== null && !isFinite(top)) top = null;
    if (top !== null) top = clamp(Math.round(top), 1, 99);
    return { game: game, score: score, top: top };
  }

  // ───────────────────────────── 결과 카드 (canvas) ─────────────────────────────

  function rr(ctx, x, y, w, h, r) {
    if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); return; }
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  function clipText(s, max) {
    s = String(s == null ? '' : s);
    return s.length > max ? s.slice(0, max - 1) + '…' : s;
  }

  function drawResultCard(canvas, data) {
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext('2d');
    var W = canvas.width, H = canvas.height;
    var FONT = '"Noto Sans KR","Noto Sans CJK KR","Apple SD Gothic Neo","Malgun Gothic","Segoe UI",sans-serif';

    var g = ctx.createLinearGradient(0, 0, W, H);
    g.addColorStop(0, '#1b1658');
    g.addColorStop(1, '#3a1d6e');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);

    ctx.fillStyle = 'rgba(255,216,77,0.12)';
    ctx.beginPath(); ctx.arc(120, 960, 220, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = 'rgba(124,240,200,0.10)';
    ctx.beginPath(); ctx.arc(980, 120, 200, 0, Math.PI * 2); ctx.fill();

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';

    // 브랜드 배지
    ctx.fillStyle = '#ffd84d';
    rr(ctx, W / 2 - 220, 64, 440, 70, 35); ctx.fill();
    ctx.fillStyle = '#1a1440';
    ctx.font = '900 32px ' + FONT;
    ctx.fillText('🎮 ' + t('brand.name'), W / 2, 101);

    // 게임 이모지
    ctx.font = '140px ' + FONT;
    ctx.fillText(data.emoji || EMOJI[data.game] || '🎮', W / 2, 285);

    // 게임 이름
    ctx.fillStyle = '#e8e5ff';
    ctx.font = '800 48px ' + FONT;
    ctx.fillText(clipText(t('card.' + data.game + '.title'), 24), W / 2, 425);

    // 점수
    ctx.fillStyle = '#ffd84d';
    ctx.font = '900 140px ' + FONT;
    ctx.fillText(clipText(formatScore(data.game, data.value), 14), W / 2, 580);

    // 등급
    var gradeText = t('grade.' + data.game + '.' + data.gradeKey);
    ctx.font = '900 44px ' + FONT;
    var gw = Math.min(W - 140, Math.max(380, ctx.measureText(gradeText).width + 110));
    ctx.fillStyle = 'rgba(255,255,255,0.12)';
    rr(ctx, W / 2 - gw / 2, 695, gw, 96, 48); ctx.fill();
    ctx.strokeStyle = '#4a449a'; ctx.lineWidth = 4;
    rr(ctx, W / 2 - gw / 2, 695, gw, 96, 48); ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.fillText(gradeText, W / 2, 745);

    // 상위 %
    ctx.fillStyle = '#7cf0c8';
    ctx.font = '900 52px ' + FONT;
    ctx.fillText(t('result.cardTop', { top: data.top }), W / 2, 872);

    // 워터마크 · CTA
    ctx.fillStyle = '#a9a4d6';
    ctx.font = '700 32px ' + FONT;
    ctx.fillText(t('result.cardWatermark'), W / 2, 950);
    ctx.fillStyle = '#ffd84d';
    ctx.font = '900 38px ' + FONT;
    ctx.fillText(t('result.cardCta'), W / 2, 1012);
  }

  // ───────────────────────────── 로컬 최고 기록 ─────────────────────────────

  function loadBests() {
    try {
      var o = JSON.parse(localStorage.getItem(BEST_KEY) || '{}');
      return o && typeof o === 'object' ? o : {};
    } catch (e) { return {}; }
  }
  function saveBest(game, value) {
    var bests = loadBests();
    var prev = bests[game];
    var hasPrev = (typeof prev === 'number' && isFinite(prev));
    var g = GAMES[game];
    var isBetter = !hasPrev || (g.lowerBetter ? value < prev : value > prev);
    if (isBetter) {
      bests[game] = value;
      try { localStorage.setItem(BEST_KEY, JSON.stringify(bests)); } catch (e) { /* 저장소 차단 */ }
    }
    return isBetter && hasPrev;
  }
  function updateHubBests() {
    var bests = loadBests();
    Object.keys(GAMES).forEach(function (game) {
      var el = document.getElementById('best-' + game);
      if (!el) return;
      var v = bests[game];
      if (typeof v === 'number' && isFinite(v)) {
        el.textContent = formatScore(game, v);
        el.classList.add('has-best');
      } else {
        el.textContent = t('hub.noBest');
        el.classList.remove('has-best');
      }
    });
  }

  // ───────────────────────────── 게임 상태/타이머 ─────────────────────────────

  var state = {
    current: null,
    abort: null,
    timeouts: [],
    intervals: [],
    result: null,
    challenge: null,
    reac: null,
    seq: null,
    mem: null
  };
  var panels = {};

  // ───────────────────────────── 실시간 순위표 (TOP 10) ─────────────────────────────

  var lbState = {
    hub: { game: 'reaction', period: 'all', data: null, error: false, loading: false, seq: 0 },
    result: { game: 'reaction', period: 'all', data: null, error: false, loading: false, seq: 0 }
  };

  function loadMine() {
    try {
      var o = JSON.parse(localStorage.getItem(MINE_KEY) || '{}');
      return o && typeof o === 'object' ? o : {};
    } catch (e) { return {}; }
  }
  function saveMine(game, nickname, score) {
    var o = loadMine();
    o[game] = { nickname: nickname, score: score };
    try { localStorage.setItem(MINE_KEY, JSON.stringify(o)); } catch (e) { /* 저장소 차단 */ }
  }
  function mineFor(game) {
    var m = loadMine()[game];
    return (m && typeof m.nickname === 'string') ? m : null;
  }

  function lbWidget(scope) { return $(scope === 'result' ? 'lb-result' : 'lb-hub'); }

  function fetchLeaderboard(game, period) {
    return apiFetch('/api/leaderboard?game=' + encodeURIComponent(game) + '&period=' + encodeURIComponent(period), { method: 'GET' }, 4000).then(function (res) {
      if (!res.ok || !res.data || !res.data.ok) throw new Error('bad_response');
      return res.data;
    });
  }

  function loadLeaderboard(scope, reset) {
    var st = lbState[scope];
    if (!st) return;
    if (reset) { st.data = null; st.error = false; }
    st.loading = true;
    st.seq += 1;
    var seq = st.seq;
    renderLeaderboard(scope);
    fetchLeaderboard(st.game, st.period).then(function (data) {
      if (st.seq !== seq) return;
      st.loading = false;
      st.error = false;
      st.data = data;
      renderLeaderboard(scope);
    }).catch(function () {
      if (st.seq !== seq) return;
      st.loading = false;
      st.error = true;
      st.data = null;
      renderLeaderboard(scope);
    });
  }

  function renderLeaderboard(scope) {
    var w = lbWidget(scope);
    var st = lbState[scope];
    if (!w || !st) return;
    Array.prototype.forEach.call(w.querySelectorAll('[data-lb-game]'), function (btn) {
      var on = btn.getAttribute('data-lb-game') === st.game;
      btn.classList.toggle('is-on', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    Array.prototype.forEach.call(w.querySelectorAll('[data-lb-period]'), function (btn) {
      var on = btn.getAttribute('data-lb-period') === st.period;
      btn.classList.toggle('is-on', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    var list = w.querySelector('.lb-list');
    var summary = w.querySelector('.lb-summary');
    var status = w.querySelector('.lb-status');
    if (!list || !status) return;
    list.innerHTML = '';
    status.classList.remove('is-error');
    status.textContent = '';
    if (summary) { summary.hidden = true; summary.textContent = ''; }
    if (st.loading) {
      status.textContent = t('lb.loading');
      return;
    }
    if (st.error) {
      status.textContent = t('lb.error');
      status.classList.add('is-error');
      return;
    }
    var data = st.data;
    if (!data) return;
    var entries = data.entries || [];
    var mine = mineFor(st.game);
    if (!entries.length) {
      var empty = document.createElement('li');
      empty.className = 'lb-empty';
      empty.textContent = t('lb.empty');
      list.appendChild(empty);
    } else {
      entries.forEach(function (e) {
        var isMine = !!(mine && mine.nickname === e.nickname && Number(mine.score) === Number(e.score));
        var li = document.createElement('li');
        li.className = 'lb-row' + (e.rank <= 3 ? ' lb-top lb-top-' + e.rank : '') + (isMine ? ' is-mine' : '');
        li.setAttribute('data-rank', String(e.rank));
        var rank = document.createElement('span');
        rank.className = 'lb-rank' + (e.rank <= 3 ? ' medal medal-' + e.rank : '');
        rank.textContent = String(e.rank);
        var nick = document.createElement('span');
        nick.className = 'lb-nick';
        nick.appendChild(document.createTextNode(String(e.nickname)));
        if (isMine) {
          var tag = document.createElement('span');
          tag.className = 'lb-mine-tag';
          tag.textContent = t('lb.mine');
          nick.appendChild(tag);
        }
        var score = document.createElement('span');
        score.className = 'lb-score';
        score.textContent = formatScore(st.game, e.score);
        var date = document.createElement('time');
        date.className = 'lb-date';
        date.setAttribute('datetime', String(e.created_at || ''));
        date.textContent = formatLbDate(e.created_at, st.period);
        li.appendChild(rank);
        li.appendChild(nick);
        li.appendChild(score);
        li.appendChild(date);
        list.appendChild(li);
      });
    }
    if (summary && data.count > 0) {
      summary.hidden = false;
      summary.textContent = t('lb.summary', {
        n: data.count,
        first: data.topScore != null ? formatScore(st.game, data.topScore) : '-',
        tenth: data.tenthScore != null ? formatScore(st.game, data.tenthScore) : '-'
      });
    }
  }

  function renderAllLeaderboards() {
    renderLeaderboard('hub');
    renderLeaderboard('result');
  }

  function later(fn, ms) {
    var id = setTimeout(function () { fn(); }, Math.max(0, ms));
    state.timeouts.push(id);
    return id;
  }
  function clearTimers() {
    state.timeouts.forEach(function (id) { clearTimeout(id); });
    state.intervals.forEach(function (id) { clearInterval(id); });
    state.timeouts = [];
    state.intervals = [];
  }
  function stopGame() {
    clearTimers();
    if (state.abort) { try { state.abort.abort(); } catch (e) { /* noop */ } }
    state.abort = null;
  }

  function hideResult() {
    if (resultPanel()) {
      resultPanel().hidden = true;
      resultPanel().setAttribute('data-source', 'none');
    }
    state.result = null;
  }
  function resultPanel() { return $('result-panel'); }
  function gameViewEl() { return $('game-view'); }
  function hubEl() { return $('hub'); }

  function showHub(opts) {
    stopGame();
    hideResult();
    state.current = null;
    gameViewEl().hidden = true;
    hubEl().hidden = false;
    var lbSec = $('leaderboard');
    if (lbSec) lbSec.hidden = false;
    Object.keys(panels).forEach(function (k) { panels[k].hidden = true; });
    updateHubBests();
    if (state.lastGame && GAMES[state.lastGame]) lbState.hub.game = state.lastGame;
    loadLeaderboard('hub', true);
    if (!opts || opts.scroll !== false) {
      try { hubEl().scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { /* noop */ }
    }
  }

  function startGame(game) {
    if (!GAMES[game]) return;
    stopGame();
    hideResult();
    state.current = game;
    hubEl().hidden = true;
    var lbSec = $('leaderboard');
    if (lbSec) lbSec.hidden = true;
    gameViewEl().hidden = false;
    Object.keys(panels).forEach(function (k) { panels[k].hidden = (k !== game); });
    $('game-title').textContent = t('card.' + game + '.title');
    try { gameViewEl().scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { /* noop */ }
    var ac = new AbortController();
    state.abort = ac;
    if (game === 'reaction') initReaction(ac.signal);
    else if (game === 'sequence') initSequence(ac.signal);
    else initMemory(ac.signal);
  }

  // ───────────────────────────── 1) 반응속도 ─────────────────────────────

  function initReaction(signal) {
    var zone = $('reaction-zone'), title = $('reaction-title'), sub = $('reaction-sub'), dots = $('reaction-dots');
    var st = state.reac = { phase: 'idle', rounds: [], goAt: 0 };
    renderDots();
    setZone('idle');
    zone.addEventListener('click', onZoneClick, { signal: signal });

    function renderDots() {
      var items = dots.querySelectorAll('li');
      Array.prototype.forEach.call(items, function (li, i) {
        var done = i < st.rounds.length;
        li.classList.toggle('done', done);
        li.title = done ? (Math.round(st.rounds[i]) + 'ms') : '';
      });
    }
    function setZone(phase) {
      st.phase = phase;
      zone.setAttribute('data-state', phase);
      if (phase === 'idle') { title.textContent = t('reaction.idleTitle'); sub.textContent = t('reaction.idleSub'); }
      else if (phase === 'wait') { title.textContent = t('reaction.waitTitle'); sub.textContent = t('reaction.waitSub'); }
      else if (phase === 'go') { title.textContent = t('reaction.goTitle'); sub.textContent = t('reaction.goSub'); }
      else if (phase === 'early') { title.textContent = t('reaction.earlyTitle'); sub.textContent = t('reaction.earlySub'); }
    }
    function beginWait() {
      setZone('wait');
      var lo = timing('reactionMinMs', 1200);
      var hi = timing('reactionMaxMs', 3200);
      if (hi < lo) hi = lo;
      var delay = lo + Math.random() * (hi - lo);
      later(function () {
        if (st.phase !== 'wait') return;
        setZone('go');
        st.goAt = now();
      }, delay);
    }
    function record() {
      var ms = Math.max(1, Math.round(now() - st.goAt));
      st.rounds.push(ms);
      renderDots();
      if (st.rounds.length >= 5) { st.phase = 'done'; showResult('reaction', Math.round(mean(st.rounds))); return; }
      setZone('between');
      title.textContent = t('reaction.roundTime', { n: st.rounds.length, v: ms });
      sub.textContent = t('reaction.roundDone', { v: ms });
      later(function () { beginWait(); }, timing('reactionNextMs', 800));
    }
    function onZoneClick() {
      if (st.phase === 'idle' || st.phase === 'early') { beginWait(); return; }
      if (st.phase === 'wait') {
        clearTimers();
        setZone('early');
        return;
      }
      if (st.phase === 'go') { record(); return; }
      // between / done 중 클릭은 무시
    }
  }

  // ───────────────────────────── 2) 1~25 숫자 순서 터치 ─────────────────────────────

  function initSequence(signal) {
    var startBtn = $('seq-start'), startRow = $('seq-start-row'), hud = $('seq-hud');
    var board = $('seq-board'), countdown = $('seq-countdown');
    var nextEl = $('seq-next'), timerEl = $('seq-timer'), missEl = $('seq-miss');
    var st = state.seq = { running: false, next: 1, miss: 0, startedAt: 0 };

    startRow.hidden = false;
    hud.hidden = true;
    board.hidden = true;
    countdown.hidden = true;
    board.innerHTML = '';
    nextEl.textContent = '1';
    missEl.textContent = '0';
    timerEl.textContent = '0.00';

    startBtn.addEventListener('click', function () { beginCountdown(); }, { signal: signal });
    board.addEventListener('click', function (e) {
      var cell = e.target && e.target.closest ? e.target.closest('.seq-cell') : null;
      if (!cell || !st.running || cell.classList.contains('done')) return;
      var n = Number(cell.getAttribute('data-n'));
      if (n === st.next) {
        cell.classList.add('done');
        st.next += 1;
        nextEl.textContent = st.next <= 25 ? String(st.next) : '✓';
        if (st.next > 25) finish();
      } else {
        st.miss += 1;
        missEl.textContent = String(st.miss);
        cell.classList.add('wrong');
        later(function () { cell.classList.remove('wrong'); }, 260);
      }
    }, { signal: signal });

    function beginCountdown() {
      startRow.hidden = true;
      board.hidden = true;
      hud.hidden = true;
      countdown.hidden = false;
      var steps = ['3', '2', '1'];
      var i = 0;
      function tick() {
        if (i < steps.length) {
          countdown.textContent = steps[i];
          i += 1;
          later(tick, timing('countdownStepMs', 350));
        } else {
          countdown.textContent = t('sequence.countdownGo');
          later(startBoard, timing('countdownStepMs', 350));
        }
      }
      tick();
    }
    function startBoard() {
      countdown.hidden = true;
      var nums = makeBoard();
      board.innerHTML = '';
      nums.forEach(function (n) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'seq-cell';
        b.setAttribute('data-n', String(n));
        b.textContent = String(n);
        board.appendChild(b);
      });
      board.hidden = false;
      hud.hidden = false;
      st.running = true;
      st.next = 1;
      st.miss = 0;
      nextEl.textContent = '1';
      missEl.textContent = '0';
      timerEl.textContent = '0.00';
      st.startedAt = now();
      var id = setInterval(function () {
        if (!st.running) return;
        timerEl.textContent = ((now() - st.startedAt) / 1000).toFixed(2);
      }, 50);
      state.intervals.push(id);
    }
    function finish() {
      st.running = false;
      clearTimers();
      var secs = roundTo((now() - st.startedAt) / 1000, 2);
      timerEl.textContent = secs.toFixed(2);
      showResult('sequence', secs);
    }
  }

  // ───────────────────────────── 3) 기억력 패턴 ─────────────────────────────

  function initMemory(signal) {
    var startBtn = $('mem-start'), startRow = $('mem-start-row'), hud = $('mem-hud');
    var board = $('mem-board'), statusEl = $('mem-status');
    var levelEl = $('mem-level'), gridEl = $('mem-grid');
    var st = state.mem = { level: 1, maxCleared: 0, phase: 'idle', pattern: [], selected: [], grid: 3 };

    startRow.hidden = false;
    hud.hidden = true;
    board.hidden = true;
    board.innerHTML = '';
    statusEl.textContent = '';

    startBtn.addEventListener('click', function () {
      st.level = 1;
      st.maxCleared = 0;
      startRow.hidden = true;
      startLevel();
    }, { signal: signal });

    board.addEventListener('click', function (e) {
      var cell = e.target && e.target.closest ? e.target.closest('.mem-cell') : null;
      if (!cell || st.phase !== 'input') return;
      var idx = Number(cell.getAttribute('data-idx'));
      if (st.selected.indexOf(idx) >= 0) return;
      if (st.pattern.indexOf(idx) >= 0) {
        cell.classList.add('sel');
        cell.disabled = true;
        st.selected.push(idx);
        statusEl.textContent = t('memory.input', { a: st.selected.length, b: st.pattern.length });
        if (st.selected.length === st.pattern.length) {
          st.maxCleared = Math.max(st.maxCleared, st.level);
          st.phase = 'between';
          statusEl.textContent = t('memory.correct');
          later(function () { st.level += 1; startLevel(); }, timing('memoryNextMs', 800));
        }
      } else {
        st.phase = 'between';
        cell.classList.add('wrong');
        Array.prototype.forEach.call(board.children, function (c) { c.disabled = true; });
        st.pattern.forEach(function (p) { board.children[p].classList.add('lit-reveal'); });
        statusEl.textContent = t('memory.wrong');
        later(finish, timing('memoryRevealMs', 900));
      }
    }, { signal: signal });

    function startLevel() {
      var grid = gridSizeForLevel(st.level);
      var count = cellsForLevel(st.level, grid);
      st.grid = grid;
      var cells = [];
      for (var i = 0; i < grid * grid; i += 1) cells.push(i);
      st.pattern = shuffle(cells).slice(0, count).sort(function (a, b) { return a - b; });
      st.selected = [];
      st.phase = 'show';

      hud.hidden = false;
      board.hidden = false;
      levelEl.textContent = t('memory.level', { n: st.level });
      gridEl.textContent = t('memory.grid', { n: grid });
      statusEl.textContent = t('memory.watch');
      board.style.gridTemplateColumns = 'repeat(' + grid + ',1fr)';
      board.innerHTML = '';
      for (var j = 0; j < grid * grid; j += 1) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'mem-cell';
        b.setAttribute('data-idx', String(j));
        b.disabled = true;
        board.appendChild(b);
      }
      st.pattern.forEach(function (p) { board.children[p].classList.add('lit'); });

      later(function () {
        st.pattern.forEach(function (p) { board.children[p].classList.remove('lit'); });
        st.phase = 'input';
        Array.prototype.forEach.call(board.children, function (c) { c.disabled = false; });
        statusEl.textContent = t('memory.input', { a: 0, b: st.pattern.length });
      }, memoryShowMs(st.level, grid));
    }
    function finish() {
      st.phase = 'done';
      showResult('memory', st.maxCleared);
    }
  }

  // ───────────────────────────── 결과 · API · 공유 ─────────────────────────────

  function apiFetch(path, opts, timeoutMs) {
    return new Promise(function (resolve, reject) {
      if (typeof fetch !== 'function') { reject(new Error('no_fetch')); return; }
      var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
      var done = false;
      var to = setTimeout(function () {
        if (done) return;
        done = true;
        if (ctrl) ctrl.abort();
        reject(new Error('timeout'));
      }, timeoutMs || 4000);
      var o = {};
      Object.keys(opts || {}).forEach(function (k) { o[k] = opts[k]; });
      if (ctrl) o.signal = ctrl.signal;
      fetch(path, o).then(function (resp) {
        return resp.json().then(function (data) {
          if (done) return;
          done = true;
          clearTimeout(to);
          resolve({ ok: resp.ok, status: resp.status, data: data });
        });
      }).catch(function (err) {
        if (done) return;
        done = true;
        clearTimeout(to);
        reject(err);
      });
    });
  }

  function submitScore(game, value) {
    return apiFetch('/api/scores', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ game: game, value: value, lang: (window.PlayI18N ? window.PlayI18N.getLang() : 'ko'), website: '' })
    }, 4000).then(function (res) {
      if (!res.ok || !res.data || !res.data.ok) throw new Error('bad_response');
      return res.data;
    });
  }

  function showResult(game, value) {
    var R = resultPanel();
    stopGame();
    Object.keys(panels).forEach(function (k) { panels[k].hidden = true; });

    var gradeKey = gradeFor(game, value);
    var localP = baselinePercentile(game, value);
    var newBest = saveBest(game, value);

    state.result = {
      game: game, value: value, gradeKey: gradeKey,
      percentile: localP, top: topFromPercentile(localP),
      total: null, avg: null, source: 'pending', newBest: newBest,
      scoreId: null, eligible: null, rank: null, inTop10: false,
      gapToTop10: null, gapTo1st: null, leaderboardCount: null, topScore: null, tenthScore: null,
      registered: false, nickname: null, formMsg: '', formError: false, submitting: false
    };
    state.lastGame = game;
    var nickInput = $('lb-nickname');
    if (nickInput) nickInput.value = '';
    lbState.result.game = game;
    lbState.result.period = 'all';
    R.hidden = false;
    R.setAttribute('data-source', 'pending');
    renderResult();
    loadLeaderboard('result', true);
    try { R.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { /* noop */ }

    submitScore(game, value).then(function (data) {
      if (!state.result || state.result.game !== game || state.result.value !== value) return;
      if (typeof data.percentile === 'number' && isFinite(data.percentile)) state.result.percentile = data.percentile;
      if (typeof data.top === 'number' && isFinite(data.top)) state.result.top = clamp(Math.round(data.top), 1, 99);
      else state.result.top = topFromPercentile(state.result.percentile);
      if (typeof data.grade === 'string' && data.grade) state.result.gradeKey = data.grade;
      state.result.total = (typeof data.total === 'number') ? data.total : null;
      state.result.avg = (typeof data.avg === 'number' && isFinite(data.avg)) ? data.avg : null;
      if (typeof data.id === 'number' && isFinite(data.id)) state.result.scoreId = data.id;
      state.result.eligible = (data.eligible !== false);
      state.result.rank = (typeof data.rank === 'number' && isFinite(data.rank)) ? data.rank : null;
      state.result.inTop10 = !!data.in_top10;
      state.result.gapToTop10 = (typeof data.gap_to_top10 === 'number' && isFinite(data.gap_to_top10)) ? data.gap_to_top10 : null;
      state.result.gapTo1st = (typeof data.gap_to_1st === 'number' && isFinite(data.gap_to_1st)) ? data.gap_to_1st : null;
      state.result.leaderboardCount = (typeof data.leaderboardCount === 'number') ? data.leaderboardCount : null;
      state.result.topScore = (typeof data.topScore === 'number') ? data.topScore : null;
      state.result.tenthScore = (typeof data.tenthScore === 'number') ? data.tenthScore : null;
      state.result.registered = !!data.registered;
      state.result.nickname = (typeof data.nickname === 'string' && data.nickname) ? data.nickname : null;
      state.result.source = 'api';
      renderResult();
      R.setAttribute('data-source', 'api');
    }).catch(function () {
      if (!state.result || state.result.game !== game || state.result.value !== value) return;
      state.result.source = 'local';
      renderResult();
      R.setAttribute('data-source', 'local');
    });
  }

  function renderResult() {
    var r = state.result;
    if (!r) return;
    var game = r.game;
    $('res-emoji').textContent = EMOJI[game] || '🎮';
    $('res-title').textContent = t('card.' + game + '.title');
    $('res-label').textContent = t('result.' + game + '.label');
    $('res-score').textContent = formatScore(game, r.value);
    $('res-grade').textContent = t('grade.' + game + '.' + r.gradeKey);
    $('res-top').textContent = t('result.top', { top: r.top });
    $('res-percent').textContent = t(GAMES[game].lowerBetter ? 'result.percentFast' : 'result.percentHigh', { p: Math.round(r.percentile) });
    var statsEl = $('res-stats');
    if (r.source === 'api' && typeof r.total === 'number') {
      if (typeof r.avg === 'number') statsEl.textContent = t('result.participants', { n: r.total, avg: formatScore(game, r.avg) });
      else statsEl.textContent = t('result.playersOnly', { n: r.total });
    } else {
      statsEl.textContent = '';
    }
    $('res-local-note').hidden = (r.source !== 'local');
    $('res-newbest').hidden = !r.newBest;
    $('res-share').hidden = !(navigator.share && typeof navigator.share === 'function');
    renderRankBox(r);
    drawResultCard($('result-canvas'), { game: game, value: r.value, gradeKey: r.gradeKey, top: r.top, percentile: r.percentile });
  }

  function rankMessage(r) {
    if (r.eligible === false) return t('result.rankNotEligible', { rule: t('lb.rule.' + r.game) });
    if (r.rank == null || !isFinite(r.rank)) return '';
    if (r.rank === 1) return t('result.rankFirst');
    if (r.inTop10) return t('result.rankInTop10', { rank: r.rank, gap: formatScore(r.game, r.gapTo1st != null ? r.gapTo1st : 0) });
    return t('result.rankOutTop10', { rank: r.rank, gap: formatScore(r.game, r.gapToTop10 != null ? r.gapToTop10 : 0) });
  }

  function nickErrorKey(reason) {
    if (reason === 'length' || reason === 'chars' || reason === 'profanity') return 'lb.err.' + reason;
    return 'lb.err.required';
  }

  function renderRankBox(r) {
    var box = $('res-rank-box'), line = $('res-rank-line'), form = $('lb-form'), done = $('lb-form-done');
    if (!box || !line) return;
    var apiReady = (r.source === 'api' && r.scoreId !== null && r.eligible !== null);
    var msg = apiReady ? rankMessage(r) : '';
    if (msg) {
      line.textContent = msg;
      box.hidden = false;
      line.classList.toggle('is-ineligible', r.eligible === false);
    } else {
      line.textContent = '';
      box.hidden = true;
      line.classList.remove('is-ineligible');
    }
    if (form) {
      var canRegister = apiReady && r.eligible === true && r.registered === false;
      form.hidden = !canRegister;
    }
    if (done) {
      if (r.registered) {
        done.hidden = false;
        done.textContent = t('lb.form.success', { nickname: r.nickname || '', rank: (r.rank != null ? r.rank : '-') });
      } else {
        done.hidden = true;
        done.textContent = '';
      }
    }
    var msgEl = $('lb-form-msg');
    if (msgEl) {
      msgEl.textContent = r.formMsg || '';
      msgEl.classList.toggle('is-error', !!r.formError);
    }
    var input = $('lb-nickname');
    if (input) input.classList.toggle('is-invalid', !!(r.formError && r.formMsg));
    var submit = $('lb-submit');
    if (submit) {
      submit.disabled = !!r.submitting;
      submit.textContent = r.submitting ? t('lb.form.submitting') : t('lb.form.submit');
    }
  }

  function submitNickname(ev) {
    if (ev && ev.preventDefault) ev.preventDefault();
    var r = state.result;
    if (!r || r.registered || r.submitting || r.scoreId === null || r.eligible !== true) return;
    var input = $('lb-nickname');
    var raw = input ? input.value : '';
    var check = validateNickname(raw);
    if (check.code !== 'ok') {
      r.formMsg = t(nickErrorKey(check.reason));
      r.formError = true;
      renderRankBox(r);
      try { if (input) input.focus(); } catch (e) { /* noop */ }
      return;
    }
    r.submitting = true;
    r.formMsg = '';
    r.formError = false;
    renderRankBox(r);
    var target = r;
    apiFetch('/api/scores', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        scoreId: r.scoreId,
        nickname: raw,
        website: '',
        lang: (window.PlayI18N ? window.PlayI18N.getLang() : 'ko')
      })
    }, 4000).then(function (res) {
      if (state.result !== target) return;
      target.submitting = false;
      if (res.ok && res.data && res.data.ok) {
        target.registered = true;
        target.nickname = res.data.nickname || check.data.nickname;
        if (typeof res.data.rank === 'number' && isFinite(res.data.rank)) target.rank = res.data.rank;
        target.inTop10 = !!res.data.in_top10;
        if (typeof res.data.gap_to_top10 === 'number') target.gapToTop10 = res.data.gap_to_top10;
        if (typeof res.data.gap_to_1st === 'number') target.gapTo1st = res.data.gap_to_1st;
        target.eligible = (res.data.eligible !== false);
        target.formMsg = '';
        target.formError = false;
        saveMine(target.game, target.nickname, target.value);
        renderResult();
        loadLeaderboard('result', true);
        lbState.hub.game = target.game;
        loadLeaderboard('hub', true);
        return;
      }
      var d = res.data || {};
      var code = d.error || 'server_error';
      var key = 'lb.err.server';
      if (code === 'already_registered') key = 'lb.err.already';
      else if (code === 'not_eligible') key = 'lb.err.notEligible';
      else if (code === 'not_found') key = 'lb.err.notFound';
      else if (code === 'rate_limited') key = 'lb.err.rate';
      else if (code === 'validation') key = nickErrorKey(d.reason || 'required');
      target.formMsg = t(key);
      target.formError = true;
      renderRankBox(target);
    }).catch(function () {
      if (state.result !== target) return;
      target.submitting = false;
      target.formMsg = t('lb.err.server');
      target.formError = true;
      renderRankBox(target);
    });
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return legacyCopy(text); });
    }
    return Promise.resolve(legacyCopy(text));
  }
  function legacyCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch (e) { return false; }
  }

  function saveResultCard() {
    var r = state.result;
    if (!r) return;
    var canvas = $('result-canvas');
    function download(blob) {
      if (!blob) return;
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'play-' + r.game + '-result.png';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 3000);
    }
    if (canvas.toBlob) canvas.toBlob(download, 'image/png');
  }

  function challengeLine(c) {
    var gameName = t('card.' + c.game + '.short');
    var scoreText = formatScore(c.game, c.score);
    if (c.top != null) return t('challenge.line', { game: gameName, score: scoreText, p: c.top });
    return t('challenge.lineNoP', { game: gameName, score: scoreText });
  }
  function showChallenge(c) {
    state.challenge = c;
    $('challenge-line').textContent = challengeLine(c);
    $('challenge').hidden = false;
  }
  function hideChallenge(clearUrl) {
    state.challenge = null;
    $('challenge').hidden = true;
    if (clearUrl) {
      try { history.replaceState(null, '', location.pathname); } catch (e) { /* noop */ }
    }
  }

  function onLangChange() {
    updateHubBests();
    if (state.challenge) $('challenge-line').textContent = challengeLine(state.challenge);
    if (state.result) renderResult();
    renderAllLeaderboards();
  }

  // ───────────────────────────── 이벤트 연결 / 초기화 ─────────────────────────────

  function wire() {
    panels.reaction = $('panel-reaction');
    panels.sequence = $('panel-sequence');
    panels.memory = $('panel-memory');

    document.addEventListener('click', function (e) {
      var playBtn = e.target && e.target.closest ? e.target.closest('[data-play]') : null;
      if (playBtn) { startGame(playBtn.getAttribute('data-play')); return; }
      var tab = e.target && e.target.closest ? e.target.closest('.lb-widget [data-lb-game], .lb-widget [data-lb-period]') : null;
      if (!tab) return;
      var widget = tab.closest ? tab.closest('.lb-widget') : null;
      var scope = (widget && widget.id === 'lb-result') ? 'result' : 'hub';
      var st = lbState[scope];
      if (tab.hasAttribute('data-lb-game')) {
        var g = tab.getAttribute('data-lb-game');
        if (GAMES[g] && st.game !== g) { st.game = g; loadLeaderboard(scope, true); }
      } else {
        var p = tab.getAttribute('data-lb-period');
        if ((p === 'all' || p === 'today') && st.period !== p) { st.period = p; loadLeaderboard(scope, true); }
      }
    });
    $('lb-form').addEventListener('submit', submitNickname);
    $('lb-nickname').addEventListener('input', function () {
      if (state.result && state.result.formError) {
        state.result.formError = false;
        state.result.formMsg = '';
        renderRankBox(state.result);
      }
    });
    $('btn-back').addEventListener('click', function () { showHub(); });
    $('res-again').addEventListener('click', function () { if (state.result) startGame(state.result.game); });
    $('res-other').addEventListener('click', function () { showHub(); });
    $('res-save').addEventListener('click', saveResultCard);
    $('res-copy').addEventListener('click', function () {
      var r = state.result;
      if (!r) return;
      var url = buildShareUrl(r.game, r.value, r.top);
      copyText(url).then(function (ok) {
        $('res-copy-msg').textContent = ok ? t('result.copied') : t('result.copyFailed');
      });
    });
    $('res-share').addEventListener('click', function () {
      var r = state.result;
      if (!r || !navigator.share) return;
      var url = buildShareUrl(r.game, r.value, r.top);
      try {
        navigator.share({ title: t('card.' + r.game + '.title'), text: t('result.top', { top: r.top }), url: url }).catch(function () { /* 취소 */ });
      } catch (e) { /* noop */ }
    });
    $('challenge-accept').addEventListener('click', function () {
      if (state.challenge) startGame(state.challenge.game);
    });
    $('challenge-dismiss').addEventListener('click', function () { hideChallenge(true); });
    document.addEventListener('play:langchange', onLangChange);
  }

  function init() {
    wire();
    updateHubBests();
    var shared = parseShareQuery(location.search);
    if (shared) showChallenge(shared);
    renderLeaderboard('hub');
    loadLeaderboard('hub', true);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  // 테스트/디버그용 노출
  window.PlayCore = {
    GAMES: GAMES,
    LEADERBOARD_RULES: LEADERBOARD_RULES, NICKNAME_MIN: NICKNAME_MIN, NICKNAME_MAX: NICKNAME_MAX,
    NICKNAME_PROFANITY: NICKNAME_PROFANITY,
    clamp: clamp, roundTo: roundTo, mean: mean, isValidValue: isValidValue,
    shuffle: shuffle, makeBoard: makeBoard,
    gridSizeForLevel: gridSizeForLevel, cellsForLevel: cellsForLevel, memoryShowMs: memoryShowMs,
    gradeReaction: gradeReaction, gradeSequence: gradeSequence, gradeMemory: gradeMemory, gradeFor: gradeFor,
    normalCdf: normalCdf, baselinePercentile: baselinePercentile, blendedPercentile: blendedPercentile,
    topFromPercentile: topFromPercentile, formatScore: formatScore,
    escapeHtml: escapeHtml, normalizeNickname: normalizeNickname, validateNickname: validateNickname,
    isAllowedNicknameChar: isAllowedNicknameChar, isLeaderboardEligible: isLeaderboardEligible, formatLbDate: formatLbDate,
    buildShareUrl: buildShareUrl, parseShareQuery: parseShareQuery,
    rr: rr, clipText: clipText, drawResultCard: drawResultCard
  };
  window.PlayGame = {
    startGame: startGame, showHub: showHub, state: state, lbState: lbState,
    getResult: function () { return state.result; },
    submitScore: submitScore, loadLeaderboard: loadLeaderboard
  };
})();
