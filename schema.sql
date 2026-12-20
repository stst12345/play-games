-- play.1yeol.com — 미니게임 허브 D1 스키마 (익명 점수 통계만 저장, 개인정보 없음)
CREATE TABLE IF NOT EXISTS scores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  value REAL NOT NULL,
  lang TEXT NOT NULL DEFAULT 'ko',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scores_game_value ON scores (game, value);
CREATE INDEX IF NOT EXISTS idx_scores_game_created ON scores (game, created_at);

CREATE TABLE IF NOT EXISTS rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_key TEXT NOT NULL,
  action TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_events_key ON rate_events (client_key, action, created_at);
