// 🎮 play.1yeol.com 미니게임 허브 — Cloudflare Pages Functions API (D1)
// 라우트: /api/*  (functions/api/[[path]].js)
// 로컬 검증은 local_server.py(SQLite)의 동일 계약 구현으로 수행한다.
// 저장하는 것은 게임 종류·점수·시각·언어뿐인 익명 통계이며 개인정보는 받지 않는다.

const SITE_URL = 'https://play.1yeol.com';
const SITE_NAME = '미니게임 허브';
const ADSENSE_CLIENT = 'ca-pub-3132562341790872';
const ADSENSE_SLOTS = { top: '1126050140', mid: '7499886808', bottom: '9906044944' };
const BASELINE_WEIGHT = 200;
const RATE_LIMIT_DEFAULT = 200;

const GAMES = {
  reaction: { lowerBetter: true, min: 50, max: 60000, decimals: 0 },
  sequence: { lowerBetter: true, min: 0.5, max: 3600, decimals: 2 },
  memory: { lowerBetter: false, min: 0, max: 30, decimals: 0 },
};
const GAME_KEYS = Object.keys(GAMES);

const JSON_HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
};

// ───────────────────────────── 공통 헬퍼 ─────────────────────────────

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: JSON_HEADERS });
}

function jsonError(status, code, message, extra = {}) {
  return json({ ok: false, error: code, message, ...extra }, status);
}

function utcNow() {
  return new Date().toISOString();
}

function utcIsoBefore(seconds) {
  return new Date(Date.now() - seconds * 1000).toISOString();
}

function kstDayStartIso(date = new Date()) {
  const shifted = new Date(date.getTime() + 9 * 3600 * 1000);
  const day = shifted.toISOString().slice(0, 10);
  return new Date(`${day}T00:00:00+09:00`).toISOString();
}

function roundTo(value, d = 0) {
  const p = Math.pow(10, d);
  return Math.round(value * p) / p;
}

function round1(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return Math.round(n * 10) / 10;
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

async function dbAll(env, sql, params = []) {
  const stmt = env.DB.prepare(sql);
  const bound = params.length ? stmt.bind(...params) : stmt;
  const result = await bound.all();
  return result.results || [];
}

async function dbFirst(env, sql, params = []) {
  const stmt = env.DB.prepare(sql);
  const bound = params.length ? stmt.bind(...params) : stmt;
  return await bound.first();
}

async function dbRun(env, sql, params = []) {
  const stmt = env.DB.prepare(sql);
  const bound = params.length ? stmt.bind(...params) : stmt;
  return await bound.run();
}

async function readBody(request) {
  try {
    const text = await request.text();
    if (!text) return { ok: true, data: {} };
    if (text.length > 20000) return { ok: false, response: jsonError(413, 'too_large', '요청이 너무 커요.') };
    const data = JSON.parse(text);
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { ok: false, response: jsonError(400, 'invalid_json', '요청 형식이 올바르지 않아요.') };
    }
    return { ok: true, data };
  } catch (err) {
    return { ok: false, response: jsonError(400, 'invalid_json', '요청 형식이 올바르지 않아요.') };
  }
}

async function clientKey(request) {
  const ip = request.headers.get('CF-Connecting-IP') || 'local';
  const raw = `${ip}|play-scores-v1`;
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(raw));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('').slice(0, 32);
}

function rateLimit(env) {
  const n = Number(env.RATE_LIMIT_PER_HOUR);
  return Number.isFinite(n) && n > 0 ? n : RATE_LIMIT_DEFAULT;
}

// ───────────────────────────── 점수 규칙 (앱과 동일) ─────────────────────────────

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

function normalCdf(z) {
  const x = Math.abs(z);
  const tt = 1 / (1 + 0.2316419 * x);
  const d = 0.3989423 * Math.exp(-x * x / 2);
  const p = d * tt * (0.3193815 + tt * (-0.3565638 + tt * (1.781478 + tt * (-1.821256 + tt * 1.330274))));
  return z > 0 ? 1 - p : p;
}

function baselinePercentile(game, value) {
  const v = Number(value);
  if (!Number.isFinite(v)) return 50;
  let p = 50;
  if (game === 'reaction') p = 100 * (1 - normalCdf((v - 273) / 50));
  else if (game === 'sequence') p = 100 * (1 - normalCdf(Math.log(Math.max(v, 0.1) / 25) / 0.35));
  else if (game === 'memory') p = 100 / (1 + Math.exp(-(v - 5) * 0.9));
  return clamp(p, 0.5, 99.5);
}

function blendedPercentile(baseP, beaten, storedCount, weight = BASELINE_WEIGHT) {
  const n = Math.max(0, Number(storedCount) || 0);
  const b = clamp(Number(beaten) || 0, 0, n);
  if (n <= 0) return clamp(baseP, 0.5, 99.5);
  return clamp((baseP * weight + b * 100) / (weight + n), 0.5, 99.5);
}

function topFromPercentile(percentile) {
  return clamp(Math.round(100 - percentile), 1, 99);
}

function validateScore(body) {
  const game = typeof body.game === 'string' ? body.game.trim() : '';
  if (!GAME_KEYS.includes(game)) {
    return { code: 'validation', message: '게임 종류가 올바르지 않아요.', field: 'game' };
  }
  const g = GAMES[game];
  let value = body.value;
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) value = Number(value);
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return { code: 'validation', message: '점수가 올바르지 않아요.', field: 'value' };
  }
  if (game === 'memory' && !Number.isInteger(value)) {
    return { code: 'validation', message: '레벨은 정수여야 해요.', field: 'value' };
  }
  value = roundTo(value, g.decimals);
  if (value < g.min || value > g.max) {
    return { code: 'validation', message: `점수는 ${g.min}~${g.max} 범위여야 해요.`, field: 'value' };
  }
  let lang = typeof body.lang === 'string' ? body.lang.trim().toLowerCase() : 'ko';
  if (lang !== 'en') lang = 'ko';
  return { code: 'ok', data: { game, value, lang } };
}

function avgForGame(game, avg) {
  if (avg === null || avg === undefined) return null;
  const n = Number(avg);
  if (!Number.isFinite(n)) return null;
  return roundTo(n, GAMES[game].decimals === 2 ? 2 : 0);
}

// ───────────────────────────── 통계 계산 ─────────────────────────────

async function gameStats(env, game) {
  const g = GAMES[game];
  const row = await dbFirst(
    env,
    'SELECT COUNT(*) AS n, AVG(value) AS avg_value, MIN(value) AS min_value, MAX(value) AS max_value FROM scores WHERE game = ?',
    [game],
  );
  const today = await dbFirst(
    env,
    'SELECT COUNT(*) AS n FROM scores WHERE game = ? AND created_at >= ?',
    [game, kstDayStartIso()],
  );
  const count = Number(row ? row.n : 0);
  const best = count <= 0 ? null : (g.lowerBetter ? Number(row.min_value) : Number(row.max_value));
  return {
    count,
    todayCount: Number(today ? today.n : 0),
    avg: count > 0 ? avgForGame(game, row.avg_value) : null,
    best: best === null ? null : roundTo(best, g.decimals),
  };
}

async function percentileFor(env, game, value) {
  const g = GAMES[game];
  const cmp = g.lowerBetter ? '>' : '<';
  const beatenRow = await dbFirst(
    env,
    `SELECT COUNT(*) AS n FROM scores WHERE game = ? AND value ${cmp} ?`,
    [game, value],
  );
  const totalRow = await dbFirst(env, 'SELECT COUNT(*) AS n FROM scores WHERE game = ?', [game]);
  const stored = Number(totalRow ? totalRow.n : 0);
  const beaten = Number(beatenRow ? beatenRow.n : 0);
  const base = baselinePercentile(game, value);
  const percentile = round1(blendedPercentile(base, beaten, stored, BASELINE_WEIGHT));
  return { percentile, basePercentile: round1(base), beaten, stored };
}

async function statsPayload(env, onlyGame) {
  const keys = onlyGame ? [onlyGame] : GAME_KEYS;
  const stats = {};
  let total = 0;
  for (const game of keys) {
    const s = await gameStats(env, game);
    stats[game] = s;
    total += s.count;
  }
  return { ok: true, stats, total };
}

async function listAllStats(env, url) {
  const game = (url.searchParams.get('game') || '').trim();
  if (game && !GAME_KEYS.includes(game)) {
    return jsonError(400, 'validation', '게임 종류가 올바르지 않아요.', { fields: { game: '게임 종류가 올바르지 않아요.' } });
  }
  return json(await statsPayload(env, game || null));
}

async function percentileEndpoint(env, url) {
  const game = (url.searchParams.get('game') || '').trim();
  const valueRaw = url.searchParams.get('value');
  if (!GAME_KEYS.includes(game)) {
    return jsonError(400, 'validation', '게임 종류가 올바르지 않아요.', { fields: { game: '게임 종류가 올바르지 않아요.' } });
  }
  const validated = validateScore({ game, value: valueRaw });
  if (validated.code !== 'ok') {
    return jsonError(400, 'validation', validated.message, { fields: { [validated.field || 'value']: validated.message } });
  }
  const { value } = validated.data;
  const p = await percentileFor(env, game, value);
  const s = await gameStats(env, game);
  return json({
    ok: true,
    game,
    value,
    percentile: p.percentile,
    top: topFromPercentile(p.percentile),
    grade: gradeFor(game, value),
    total: s.count,
    avg: s.avg,
    best: s.best,
  });
}

async function createScore(request, env, url) {
  const parsed = await readBody(request);
  if (!parsed.ok) return parsed.response;
  const body = parsed.data;

  // 허니팟: 사람은 비워 두는 숨은 필드
  if (typeof body.website === 'string' && body.website.trim()) {
    return jsonError(400, 'spam', '요청을 처리할 수 없어요.');
  }

  const validated = validateScore(body);
  if (validated.code !== 'ok') {
    return jsonError(400, 'validation', validated.message, { fields: { [validated.field || 'value']: validated.message } });
  }
  const { game, value, lang } = validated.data;

  const key = await clientKey(request);
  const limit = rateLimit(env);
  const recent = await dbFirst(
    env,
    "SELECT COUNT(*) AS n FROM rate_events WHERE client_key = ? AND action = 'score' AND created_at >= ?",
    [key, utcIsoBefore(3600)],
  );
  if (Number(recent ? recent.n : 0) >= limit) {
    return jsonError(429, 'rate_limited', '기록이 너무 많아요. 잠시 후 다시 시도해 주세요.');
  }

  const now = utcNow();
  await dbRun(env, "INSERT INTO rate_events (client_key, action, created_at) VALUES (?, 'score', ?)", [key, now]);
  await dbRun(env, 'INSERT INTO scores (game, value, lang, created_at) VALUES (?, ?, ?, ?)', [game, value, lang, now]);

  const p = await percentileFor(env, game, value);
  const s = await gameStats(env, game);
  const top = topFromPercentile(p.percentile);
  return json({
    ok: true,
    game,
    value,
    percentile: p.percentile,
    top,
    grade: gradeFor(game, value),
    total: s.count,
    avg: s.avg,
    best: s.best,
    message: '기록을 저장했어요.',
  }, 201);
}

// ───────────────────────────── 라우터 ─────────────────────────────

async function handleGet(request, env, url, path) {
  if (path === '/api/health') {
    let dbOk = 'ok';
    try {
      const row = await dbFirst(env, 'SELECT 1 AS ok');
      if (!row || Number(row.ok) !== 1) dbOk = 'error';
    } catch (err) {
      dbOk = 'error';
    }
    return json({ ok: dbOk === 'ok', db: dbOk, runtime: 'cloudflare-pages-functions' });
  }
  if (path === '/api/config') {
    return json({
      ok: true,
      siteUrl: SITE_URL,
      siteName: SITE_NAME,
      adsense: {
        client: ADSENSE_CLIENT,
        enabled: true,
        slots: ADSENSE_SLOTS,
      },
      games: GAME_KEYS,
      baselineWeight: BASELINE_WEIGHT,
      rateLimitPerHour: rateLimit(env),
    });
  }
  if (path === '/api/stats') return await listAllStats(env, url);
  if (path === '/api/percentile') return await percentileEndpoint(env, url);
  return jsonError(404, 'not_found', '없는 API 주소예요.');
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, '') || '/';
  const method = request.method.toUpperCase();

  if (!env.DB) {
    return jsonError(500, 'db_not_configured', 'D1 데이터베이스 연결이 아직 설정되지 않았어요.');
  }
  try {
    if (method === 'OPTIONS') {
      return new Response(null, {
        status: 204,
        headers: { 'Access-Control-Allow-Methods': 'GET,POST,OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type' },
      });
    }
    if (method === 'GET') return await handleGet(request, env, url, path);
    if (method === 'POST' && path === '/api/scores') return await createScore(request, env, url);
    if (['GET', 'POST'].includes(method) && ['/api/health', '/api/config', '/api/stats', '/api/percentile', '/api/scores'].includes(path)) {
      return jsonError(405, 'method_not_allowed', '허용되지 않는 요청 방식이에요.');
    }
    return jsonError(404, 'not_found', '없는 API 주소예요.');
  } catch (err) {
    console.error('play-games api error', err && err.stack ? err.stack : err);
    return jsonError(500, 'server_error', '서버에서 문제가 생겼어요. 잠시 후 다시 시도해 주세요.');
  }
}
