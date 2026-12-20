-- play.1yeol.com 순위표(TOP 10) 마이그레이션 — 기존 scores 테이블에 nickname 컬럼과 순위표 인덱스를 추가한다.
-- 새로 만드는 DB는 schema.sql 에 이미 포함되어 있으므로 이 파일은 기존 운영 DB에만 1회 적용한다.
-- 적용(D1 대시보드 콘솔 또는 wrangler d1 execute):
--   ALTER TABLE scores ADD COLUMN nickname TEXT;
--   CREATE INDEX IF NOT EXISTS idx_scores_leaderboard ON scores (game, value) WHERE nickname IS NOT NULL;

ALTER TABLE scores ADD COLUMN nickname TEXT;
CREATE INDEX IF NOT EXISTS idx_scores_leaderboard ON scores (game, value) WHERE nickname IS NOT NULL;
