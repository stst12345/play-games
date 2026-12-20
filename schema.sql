-- play.1yeol.com — 미니게임 허브 D1 스키마
-- 익명 점수 통계(기본) + 선택 입력 닉네임(순위표 TOP 10 등재용). 개인정보(실명·이메일·전화번호)는 받지 않는다.
CREATE TABLE IF NOT EXISTS scores (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  value REAL NOT NULL,
  lang TEXT NOT NULL DEFAULT 'ko',
  created_at TEXT NOT NULL,
  nickname TEXT
);
CREATE INDEX IF NOT EXISTS idx_scores_game_value ON scores (game, value);
CREATE INDEX IF NOT EXISTS idx_scores_game_created ON scores (game, created_at);
CREATE INDEX IF NOT EXISTS idx_scores_leaderboard ON scores (game, value) WHERE nickname IS NOT NULL;

CREATE TABLE IF NOT EXISTS rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_key TEXT NOT NULL,
  action TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_events_key ON rate_events (client_key, action, created_at);
