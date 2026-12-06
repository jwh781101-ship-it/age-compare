#!/usr/bin/env python3
"""아이콘 미리보기 시트 생성 (검증용).

- 512/180 원본 확인
- iOS 홈 화면에서 보이는 크기(60pt) 스쿼클 마스킹 시뮬레이션
- 이전 아이콘(git HEAD)과 비교
출력: downloads/naistar-icon-preview.png
"""
import io
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = "/workspace/downloads/naistar-icon-preview.png"
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf"
BG = (246, 244, 255)


def squircle_mask(px, n=5.0, ss=4):
    """iOS 스타일 스쿼클(연속 곡률) 근사 마스크."""
    size = px * ss
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = (xx + 0.5) / size * 2 - 1
    v = (yy + 0.5) / size * 2 - 1
    d = (np.abs(u) ** n + np.abs(v) ** n) ** (1.0 / n)
    a = np.clip((1.0 - d) * (size / 2) * 0.9, 0, 1)  # 가장자리 1px 안티앨리어싱
    m = Image.fromarray((a * 255).astype(np.uint8), "L")
    return m.resize((px, px), Image.LANCZOS)


def rounded(im, px, n=5.0):
    im = im.convert("RGBA").resize((px, px), Image.LANCZOS)
    im.putalpha(squircle_mask(px, n))
    return im


def old_icon():
    try:
        raw = subprocess.check_output(
            ["git", "-C", ROOT, "show", "c16584b:apple-touch-icon.png"]
        )
        return Image.open(io.BytesIO(raw))
    except Exception:
        return None


def main():
    new = Image.open(os.path.join(ROOT, "apple-touch-icon.png")).convert("RGBA")
    big = Image.open(os.path.join(ROOT, "icon-512.png")).convert("RGBA")
    old = old_icon()

    W, H = 1400, 1010
    sheet = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    f_title = ImageFont.truetype(FONT, 40)
    f_h = ImageFont.truetype(FONT, 25)
    f_body = ImageFont.truetype(FONT, 17)
    f_cap = ImageFont.truetype(FONT, 16)
    f_label = ImageFont.truetype(FONT, 17)
    f_tiny = ImageFont.truetype(FONT, 14)

    d.text((48, 36), "나이스타 · 홈 화면 아이콘 개편", font=f_title, fill=(30, 24, 60))
    d.text((48, 92), "풀블리드 · #4338ca → #7c3aed 그라데이션 · 흰 별 + 골드 반짝임 + 핑크 하트",
           font=f_cap, fill=(110, 104, 140))

    # ── 왼쪽: 512 원본
    sheet.paste(big.resize((420, 420), Image.LANCZOS).convert("RGB"), (48, 150))
    d.text((48, 584), "512 × 512 · 여백·자체 둥근 테두리 없이 꽉 찬 정사각형", font=f_cap, fill=(110, 104, 140))

    # ── 오른쪽: iOS 홈 화면 시뮬레이션 패널
    px0, pw, ph = 560, 760, 300
    d.text((px0, 150), "iPhone 홈 화면 크기 시뮬레이션 (스쿼클 마스크 적용)", font=f_h, fill=(30, 24, 60))
    yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
    t = (xx / pw * 0.6 + yy / ph * 0.4)[..., None]
    base = np.array([236, 231, 251], np.float32) * (1 - t) + np.array([208, 199, 243], np.float32) * t
    sheet.paste(Image.fromarray(np.clip(base, 0, 255).astype(np.uint8)), (px0, 192))

    x = px0 + 40
    for label, px in [("60pt (180px)", 180), ("60pt (120px)", 120), ("40pt (80px)", 80)]:
        ic = rounded(new, px)
        sheet.paste(ic, (x, 214), ic)
        d.text((x, 214 + px + 8), "나이스타", font=f_label, fill=(52, 44, 92))
        d.text((x, 214 + px + 32), label, font=f_tiny, fill=(70, 62, 105))
        x += px + 46

    # ── 이전 → 새 비교 (오른쪽 아래)
    cy0 = 540
    d.text((px0, cy0), "이전 아이콘 → 새 아이콘", font=f_h, fill=(30, 24, 60))
    y = cy0 + 44
    if old is not None:
        oi = rounded(old, 180)
        sheet.paste(oi, (px0, y), oi)
        d.text((px0, y + 190), "이전 · 여백 + 둥근 테두리", font=f_cap, fill=(110, 104, 140))
    ni = rounded(new, 180)
    sheet.paste(ni, (px0 + 310, y), ni)
    d.text((px0 + 310, y + 190), "새 아이콘 · 풀블리드 + 심볼 확대", font=f_cap, fill=(110, 104, 140))

    # ── 작은 크기 가독성 (왼쪽 아래)
    d.text((48, 660), "작은 크기 가독성", font=f_h, fill=(30, 24, 60))
    x = 48
    for px in [120, 80, 60, 44, 32]:
        ic = rounded(new, px)
        sheet.paste(ic, (x, 712), ic)
        d.text((x, 712 + px + 8), f"{px}px", font=f_tiny, fill=(110, 104, 140))
        x += px + 26

    # ── maskable 원형 크롭 확인
    mk = Image.open(os.path.join(ROOT, "icon-maskable.png")).convert("RGBA")
    cd = 166
    mk = mk.resize((cd, cd), Image.LANCZOS)
    cm = Image.new("L", (cd * 4, cd * 4), 0)
    ImageDraw.Draw(cm).ellipse([0, 0, cd * 4 - 1, cd * 4 - 1], fill=255)
    mk.putalpha(cm.resize((cd, cd), Image.LANCZOS))
    sheet.paste(mk, (1180, 700), mk)
    d.text((1180, 874), "안드로이드", font=f_tiny, fill=(110, 104, 140))
    d.text((1180, 892), "maskable(원형)", font=f_tiny, fill=(110, 104, 140))

    notes = [
        "· iOS는 아이콘을 스쿼클로 자동 마스킹하므로 자체 둥근 테두리·여백 없이 꽉 채웠습니다.",
        "· 60pt(작은 홈 화면)에서도 별·반짝임·하트가 뭉개지지 않고 구분됩니다.",
        "· 안드로이드 maskable은 원형 크롭 안전영역을 위해 20% 축소한 판을 따로 출력했습니다.",
    ]
    ny = 900
    for n in notes:
        d.text((48, ny), n, font=f_cap, fill=(120, 114, 150))
        ny += 30

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sheet.save(OUT, optimize=True)
    print(OUT, sheet.size, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
