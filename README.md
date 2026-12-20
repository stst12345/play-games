# 🎮 미니게임 허브 (play.1yeol.com)

로그인 없이 1분이면 끝나는 **두뇌·반응속도 미니게임 3종** 허브입니다. Cloudflare Pages(무료) + D1(익명 점수 통계) + Google AdSense 3슬롯으로 서버비 0원에 동작합니다.
**한국어(KR) / 영어(EN)** 완전 다국어 — `/`(한국어) + `/en/`(영어 정적 페이지), 브라우저 언어 자동 감지, 상단 `KR / EN` 토글, `hreflang`·`sitemap.xml`·`og:image` 지원.

## 게임 3종

1. **⚡ 반응속도 테스트 (Reaction Time)** — 빨간 대기 → 초록 신호 순간 탭. 5회 측정 후 평균(ms)·등급·백분위. 너무 일찍 누른 판은 무효 처리 후 재측정. PC는 스페이스/엔터 키 지원.
2. **🔢 1~25 숫자 순서 터치 (1-to-25 Time Attack)** — 5×5 랜덤 숫자판에서 1→25를 순서대로 최단 시간(초, 소수 둘째 자리) 기록. 잘못 누르면 실수 카운트.
3. **🧠 기억력 패턴 테스트 (Memory Matrix)** — 3×3 → 4×4 → 5×5 판에서 잠깐 빛난 칸을 기억해 다시 터치. 레벨이 오를수록 칸 수·표시 시간 증가, 오답 시 그 시점의 최고 레벨이 기록.

## 결과 & 공유

- 게임 완료 시 **등급(5단계) · 전체 백분위(상위 %) · 참여자 수/평균** 표시
- **🏆 실시간 TOP 10 순위표**: 허브와 결과 화면에서 게임별(반응속도·1~25·기억력) × 기간별(전체 / 오늘 KST) TOP 10을 탭으로 조회. 1~3위 금/은/동 메달 배지, 내 기록 하이라이트(`localStorage play_mine_v1`), 참여자 수·1위/10위 기준값 표시
- 결과 화면의 **경쟁 문구**(`현재 전체 O위! 1위까지 OOO 차이!` / `10위까지 OOO 남았어요!`)와 **닉네임 입력 + "순위표에 기록 올리기"** 폼(한 판당 1회 등록, 등록 후 순위표 즉시 갱신). 등재 기준 미달 기록은 통계에만 저장되고 순위표에는 올라가지 않음
- **`<canvas>` 결과 카드 PNG(1080×1080)** 를 브라우저에서 바로 생성·다운로드 (`play-<game>-result.png`, 서버 전송 0건)
- **도전 링크 복사** (`https://play.1yeol.com/?game=reaction&score=245&p=12&v=1`) → 받은 사람 화면 상단에 "친구가 보낸 도전장" 배너 → 바로 도전. 모바일은 Web Share API 버튼도 노출
- 최고 기록은 브라우저 `localStorage`(`play_best_v1`)에 게임별로 저장

## 실시간 TOP 10 순위표 규칙

- **등재 기준(매크로·비정상 기록 차단)**: 반응속도 `>= 100ms`, 1~25 `>= 3.0초`, 기억력 레벨 `1~25` — 기준 밖 기록은 익명 통계에는 저장되지만 순위표에는 등재되지 않음(HTML/서버 조회 모두에서 필터)
- **닉네임(선택)**: 앞뒤 공백 제거·공백 축소, 2~12자, 한글·영문·숫자·공백·`_`·`-` 만 허용(그 외 문자·HTML 태그 입력 거절 + 출력 시 HTML 이스케이프), 기본 비속어 필터. 한 기록(`scoreId`)당 1회 등록(중복 409), 등록 요청 1시간 200건 제한(`rate_events action='leaderboard'`)
- **순위**: `reaction`·`sequence`(1~25, 별칭 `numbers`) 오름차순, `memory` 내림차순. 동점은 같은 순위(1 + 나보다 좋은 기록 수), `gap_to_top10`(10위까지 차이) / `gap_to_1st`(10위권이면 1위까지 차이), 기준 미달이면 `rank: null`
- **오늘**: 한국 시간(KST, UTC+9) 오늘 00:00 이후 기록만 (`created_at >= KST 자정 ISO`)
- 닉네임이 없던 기존 익명 행(`nickname IS NULL`)과 기존 통계·백분위는 그대로 유지(호환 마이그레이션 `migrations/001_add_leaderboard_nickname.sql`)

## 백분위 계산 (D1 익명 통계 + 내장 기준 분포)

- 저장하는 것은 **게임 종류 · 점수 · 시각 · 언어(ko/en)** 와, 순위표 등록을 선택한 경우에만 **직접 입력한 닉네임(선택)** 입니다. 실명·이메일·전화번호·계정 없음.
- 백분위 = 내장 기준 분포(가중치 200명)와 D1에 저장된 실제 익명 점수를 합산:
  `p = (baseP × 200 + beaten × 100) / (200 + storedCount)` (0.5~99.5% 클램프)
  - 반응속도: 정규분포 평균 273ms, 표준편차 50ms (낮을수록 좋음)
  - 1~25: 로그정규분포 중앙값 25초, σ=0.35 (낮을수록 좋음)
  - 기억력: 로지스틱 중심 레벨 5, 기울기 0.9 (높을수록 좋음)
- **D1 장애 시 폴백**: `/api/scores` 실패(네트워크 오류·500·타임아웃 4초) 시 내장 기준 분포만으로 백분위를 계산해 `data-source="local"` + 안내 문구와 함께 정상 표시합니다.
- 도배 방지: IP + 고정 문자열 SHA-256 해시(앞 32자) 기준 1시간 200건 제한(`RATE_LIMIT_PER_HOUR`), 허니팟 필드, 값 범위 검증.

## API 계약 (`functions/api/[[path]].js` · `local_server.py` 동일 계약)

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | `{ok, db:"ok"|"error", runtime}` |
| GET | `/api/config` | 사이트 설정 · 애드센스 3슬롯 · 게임 목록 · baselineWeight · rateLimitPerHour |
| GET | `/api/stats[?game=reaction]` | 게임별 `{count, todayCount, avg, best}` · total |
| GET | `/api/percentile?game=&value=` | 저장 없이 백분위·top·grade·total·avg·best 조회 |
| GET | `/api/leaderboard?game=&period=all\|today` | TOP 10 `{entries:[{rank,nickname,score,created_at}], count, topScore, tenthScore, order, ...}` (`game` 별칭 `numbers`→`sequence`) |
| POST | `/api/scores` | `{game, value, lang, website(허니팟), nickname?}` → 201 `{ok, id, value, percentile, top, grade, total, avg, best, eligible, registered, nickname, rank, in_top10, gap_to_top10, gap_to_1st, leaderboardCount, topScore, tenthScore}` |
| POST | `/api/scores` (닉네임 등록 모드) | `{scoreId, nickname, website}` → 200(기존 익명 기록 1건에 닉네임 부착, 통계 행 추가 없음) · `409 already_registered` · `400 not_eligible/validation` · `404 not_found` |

오류: `400 validation/not_eligible/spam/invalid_json`, `404 not_found`, `409 already_registered`, `413 too_large`, `429 rate_limited`, `405 method_not_allowed`, `500 db_not_configured/server_error`.

## 파일 구성

```
public/index.html         KR 메인 (허브·게임 3종·결과·소개·FAQ·광고 3슬롯·JSON-LD)
public/en/index.html      EN 정적 메인 (tools/build_en.py 생성 — 수정 금지, 스크립트로 재생성)
public/style.css          스타일 (다크 인디고 · 반응형 · 모바일 390px)
public/app.js             게임 로직 · 결과 카드 canvas · 공유 · API 호출/폴백 (window.PlayCore/PlayGame)
public/i18n-data.js       KR/EN 문구 사전 (window.PLAY_I18N, 201키 × 2언어)
public/i18n.js            언어 결정(?lang → /en → localStorage → navigator.language) · 즉시 전환 · 메타/JSON-LD 갱신
public/privacy.html · public/en/privacy.html   개인정보처리방침 (KR/EN)
public/ads.txt · robots.txt · sitemap.xml · _headers · og-image.png
tools/build_en.py         en/index.html 생성기 + ko JSON-LD 동기화 (--check)
tools/make_og.py          og-image.png(1200×630) 생성기
functions/api/[[path]].js Cloudflare Pages Functions API (D1)
local_server.py           로컬 테스트 서버 (SQLite 동일 계약 + public/ 정적 서빙)
schema.sql · migrations/001_add_leaderboard_nickname.sql · wrangler.toml (D1 바인딩 DB · pages_build_output_dir=public)
tests/test_core.py        순수 로직 단위 · JS↔Py 패리티 · 정적 상수
tests/test_api.py         local_server HTTP API 계약 테스트
tests/test_i18n.py        KR/EN 정적 SEO · 사전 · 광고 슬롯 · sitemap · build_en --check
tests/test_ui.py          Playwright UI 실동작 + 스크린샷(screenshots/)
```

## 애드센스 3슬롯 (play.1yeol.com 전용 · ca-pub-3132562341790872)

| 위치 | 단위 이름 | 슬롯 ID | 파라미터 |
|---|---|---|---|
| 상단 디스플레이 (`.ad-top`, 히어로 아래) | `play_상단_디스플레이` | `1126050140` | `data-ad-format="auto"` `data-full-width-responsive="true"` |
| 중간 인아티클 (`.ad-mid`, 소개 문단 사이) | `play_중간_인아티클` | `7499886808` | `data-ad-layout="in-article"` `data-ad-format="fluid"` |
| 하단 멀티플렉스 (`.ad-bottom`, FAQ 아래) | `play_하단_멀티플렉스` | `9906044944` | `data-ad-format="autorelaxed"` |

광고는 게임 조작 영역과 겹치지 않도록 게임 뷰 바깥(허브 상단·본문·FAQ 아래)에만 배치하며, 슬롯마다 넉넉한 여백(`.ad-wrap`)을 둡니다.

## 로컬 실행 · 테스트

```bash
python3 local_server.py --port 8787 --reset      # http://127.0.0.1:8787
python3 tools/build_en.py                        # i18n-data.js 수정 후 en/index.html 재생성
python3 tests/test_core.py                       # 440건
python3 tests/test_api.py                        # 462건
python3 tests/test_i18n.py                       # 212건
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py   # 245건 + 스크린샷 21장
```

- **정적 자산 캐시 버스팅**: `index.html`의 `style.css`·`i18n-data.js`·`i18n.js`·`app.js` 참조에 `?v=YYYYMMDDx`(현재 `20261220c`)를 붙입니다. 자산을 수정하면 버전을 올린 뒤 `tools/build_en.py`로 `/en/` 페이지를 재생성하세요(`absolutize_assets`가 쿼리 포함 경로를 그대로 절대경로화).

## 배포 (표준 파이프라인)

GitHub `stst12345/play-games` → Cloudflare Pages(프로젝트 `play-games`, Git 연결, 빌드 명령 없음, 출력 `public`) → D1 `play-games-db` 바인딩(wrangler.toml `DB`) → `play.1yeol.com` 커스텀 도메인(CNAME → `play-games.pages.dev`) → Google AdSense 3슬롯 · Search Console `sitemap.xml` 제출.

## 라이브 상태 (2026-12-20)

- **라이브**: https://play.1yeol.com · https://play.1yeol.com/en/ — HTTP 200 · SSL 정상 · `http→https` 301
- **저장소**: https://github.com/stst12345/play-games (공개) · Pages `play-games` → https://play-games-7en.pages.dev
- **D1**: `play-games-db` (`395f5f76-25ea-4c57-8de2-8b9902a5edd3`) — `scores`(nickname 포함)·`rate_events` 테이블과 순위표 부분 인덱스 적용, `/api/health` db ok
- **TOP 10 순위표**: 2026-12-20 라이브 추가 — `scores.nickname` 마이그레이션 적용, `/api/leaderboard` KR/EN 허브·결과 화면 탭, 경쟁 문구·닉네임 등록 폼
- **애드센스 3슬롯**: `1126050140`(상단 디스플레이, 라이브 렌더 986×280) · `7499886808`(중간 인아티클) · `9906044944`(하단 멀티플렉스) — 3슬롯 모두 `adsbygoogle-status=done` 요청 확인
- **테스트**: 로컬 1359건(core 440 · api 462 · i18n 212 · ui 245) + 라이브 검증 120/120 (`work/play-games-leaderboard-live-check.py`, `work/play-games-leaderboard-live/`)
- **서치콘솔**: `sitemap.xml` 제출 성공(4 URL), `https://play.1yeol.com/` 색인 생성 요청은 일일 할당량 초과로 다음 날 이월
