#!/usr/bin/env python3
"""og-image.png (1200x630) — 미니게임 허브 공유 카드 대표 이미지."""
import pathlib
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "public" / "og-image.png"
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"

W, H = 1200, 630
BG1 = (27, 22, 88)
BG2 = (58, 29, 110)
INK = (244, 242, 255)
YELLOW = (255, 216, 77)
MINT = (124, 240, 200)
MUTED = (169, 164, 214)
CARD = (28, 24, 80)


def f(size):
    return ImageFont.truetype(FONT, size)


img = Image.new("RGB", (W, H), BG1)
d = ImageDraw.Draw(img)

# 대각선 그라데이션
for y in range(H):
    for_x = y / H
    r = int(BG1[0] + (BG2[0] - BG1[0]) * for_x)
    g = int(BG1[1] + (BG2[1] - BG1[1]) * for_x)
    b = int(BG1[2] + (BG2[2] - BG1[2]) * for_x)
    d.line([(0, y), (W, y)], fill=(r, g, b))

# 장식 원
d.ellipse([-140, 430, 260, 830], fill=(40, 33, 110))
d.ellipse([980, -140, 1360, 240], fill=(60, 34, 118))

# 브랜드 배지
d.rounded_rectangle([52, 40, 292, 104], radius=32, fill=YELLOW)
d.text((70, 56), "🎮 미니게임 허브", font=f(30), fill=(26, 20, 64))
d.text((310, 58), "play.1yeol.com", font=f(24), fill=MUTED)

# 헤드라인
d.text((56, 140), "두뇌·반응속도", font=f(66), fill=INK, stroke_width=2, stroke_fill=INK)
d.text((56, 222), "미니게임 3종", font=f(66), fill=YELLOW, stroke_width=2, stroke_fill=YELLOW)
d.text((58, 320), "1분이면 끝! 로그인 없이 무료, 결과 카드 PNG 저장까지", font=f(25), fill=MUTED)

# 게임 카드 3장
cards = [
    ("⚡", "반응속도 테스트", "5회 평균 ms · 백분위"),
    ("🔢", "1~25 숫자 터치", "5×5 타임어택 · 최단 시간"),
    ("🧠", "기억력 패턴", "3×3 → 4×4 → 5×5"),
]
cw, ch, gap = 340, 130, 20
x0 = 56
y0 = 392
for i, (emoji, title, sub) in enumerate(cards):
    x = x0 + i * (cw + gap)
    d.rounded_rectangle([x + 6, y0 + 6, x + cw + 6, y0 + ch + 6], radius=20, fill=(10, 8, 35))
    d.rounded_rectangle([x, y0, x + cw, y0 + ch], radius=20, fill=CARD, outline=(74, 68, 154), width=3)
    d.text((x + 18, y0 + 14), emoji, font=f(44), fill=INK)
    d.text((x + 84, y0 + 24), title, font=f(24), fill=INK)
    d.text((x + 84, y0 + 70), sub, font=f(17), fill=MUTED)

# CTA
d.rounded_rectangle([56, 548, 420, 600], radius=26, fill=MINT)
d.text((76, 556), "play.1yeol.com", font=f(28), fill=(16, 14, 50))

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT, "PNG", optimize=True)
print("wrote", OUT, OUT.stat().st_size, "bytes")
