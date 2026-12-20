# 🎮 미니게임 허브 (play.1yeol.com)

로그인 없이 1분이면 끝나는 **두뇌·반응속도 미니게임 3종** 허브입니다. Cloudflare Pages(무료) + D1(익명 점수 통계) + Google AdSense 3슬롯으로 서버비 0원에 동작합니다.
**한국어(KR) / 영어(EN)** 완전 다국어 — `/`(한국어) + `/en/`(영어 정적 페이지), 브라우저 언어 자동 감지, 상단 `KR / EN` 토글, `hreflang`·`sitemap.xml`·`og:image` 지원.

## 게임 3종

1. **⚡ 반응속도 테스트 (Reaction Time)** — 빨간 대기 → 초록 신호 순간 탭. 5회 측정 후 평균(ms)·등급·백분위. 너무 일찍 누른 판은 무효 처리 후 재측정. PC는 스페이스/엔터 키 지원.
2. **🔢 1~25 숫자 순서 터치 (1-to-25 Time Attack)** — 5×5 랜덤 숫자판에서 1→25를 순서대로 최단 시간(초, 소수 둘째 자리) 기록. 잘못 누르면 실수 카운트.
3. **🧠 기억력 패턴 테스트 (Memory Matrix)** — 3×3 → 4×4 → 5×5 판에서 잠깐 빛난 칸을 기억해 다시 터치. 레벨이 오를수록 칸 수·표시 시간 증가, 오답 시 그 시점의 최고 레벨이 기록.

## 결과 & 공유

- 게임 완료 시 **등급(5단계) · 전체 백분위(상위 %) · 참여자 수/평균** 표시
- **`<canvas>` 결과 카드 PNG(1080×1080)** 를 브라우저에서 바로 생성·다운로드 (`play-<game>-result.png`, 서버 전송 0건)
- **도전 링크 복사** (`https://play.1yeol.com/?game=reaction&score=245&p=12&v=1`) → 받은 사람 화면 상단에 "친구가 보낸 도전장" 배너 → 바로 도전. 모바일은 Web Share API 버튼도 노출
- 최고 기록은 브라우저 `localStorage`(`play_best_v1`)에 게임별로 저장

## 백분위 계산 (D1 익명 통계 + 내장 기준 분포)

- 저장하는 것은 **게임 종류 · 점수 · 시각 · 언어(ko/en)** 뿐입니다. 개인정보·댓글·계정 없음.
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
| POST | `/api/scores` | `{game, value, lang, website(허니팟)}` → 201 `{ok, value, percentile, top, grade, total, avg, best}` |

오류: `400 validation/spam/invalid_json`, `413 too_large`, `429 rate_limited`, `405 method_not_allowed`, `404 not_found`, `500 db_not_configured/server_error`.

## 파일 구성

```
public/index.html         KR 메인 (허브·게임 3종·결과·소개·FAQ·광고 3슬롯·JSON-LD)
public/en/index.html      EN 정적 메인 (tools/build_en.py 생성 — 수정 금지, 스크립트로 재생성)
public/style.css          스타일 (다크 인디고 · 반응형 · 모바일 390px)
public/app.js             게임 로직 · 결과 카드 canvas · 공유 · API 호출/폴백 (window.PlayCore/PlayGame)
public/i18n-data.js       KR/EN 문구 사전 (window.PLAY_I18N, 165키 × 2언어)
public/i18n.js            언어 결정(?lang → /en → localStorage → navigator.language) · 즉시 전환 · 메타/JSON-LD 갱신
public/privacy.html · public/en/privacy.html   개인정보처리방침 (KR/EN)
public/ads.txt · robots.txt · sitemap.xml · _headers · og-image.png
tools/build_en.py         en/index.html 생성기 + ko JSON-LD 동기화 (--check)
tools/make_og.py          og-image.png(1200×630) 생성기
functions/api/[[path]].js Cloudflare Pages Functions API (D1)
local_server.py           로컬 테스트 서버 (SQLite 동일 계약 + public/ 정적 서빙)
schema.sql · wrangler.toml (D1 바인딩 DB · pages_build_output_dir=public)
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
python3 tests/test_core.py                       # 253건
python3 tests/test_api.py                        # 163건
python3 tests/test_i18n.py                       # 123건
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py   # 153건 + 스크린샷 16장
```

## 배포 (표준 파이프라인)

GitHub `stst12345/play-games` → Cloudflare Pages(프로젝트 `play-games`, Git 연결, 빌드 명령 없음, 출력 `public`) → D1 `play-games-db` 바인딩(wrangler.toml `DB`) → `play.1yeol.com` 커스텀 도메인(CNAME → `play-games.pages.dev`) → Google AdSense 3슬롯 · Search Console `sitemap.xml` 제출.

## 라이브 상태 (2026-12-20)

- **라이브**: https://play.1yeol.com · https://play.1yeol.com/en/ — HTTP 200 · SSL 정상 · `http→https` 301
- **저장소**: https://github.com/stst12345/play-games (공개) · Pages `play-games` → https://play-games-7en.pages.dev
- **D1**: `play-games-db` (`395f5f76-25ea-4c57-8de2-8b9902a5edd3`) — `scores`·`rate_events` 테이블 적용, `/api/health` db ok
- **애드센스 3슬롯**: `1126050140`(상단 디스플레이, 라이브 렌더 986×280) · `7499886808`(중간 인아티클) · `9906044944`(하단 멀티플렉스) — 3슬롯 모두 `adsbygoogle-status=done` 요청 확인
- **테스트**: 로컬 692건(core 253 · api 163 · i18n 123 · ui 153) + 라이브 검증 87/87 (`work/play-games-live-check.py`, `work/play-games-live/`)
- **서치콘솔**: `sitemap.xml` 제출 성공(4 URL), `https://play.1yeol.com/` 색인 생성 요청은 일일 할당량 초과로 다음 날 이월
