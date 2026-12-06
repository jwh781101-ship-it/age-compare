#!/usr/bin/env python3
"""나이스타 '홈 화면에 추가' 아이콘 생성기.

디자인
  · 풀블리드 정사각형 (여백·자체 둥근 테두리 없음 — iOS 스쿼클 마스크가 알아서 깎음)
  · 보라~인디고 대각선 그라데이션  #4338ca → #7c3aed
  · 가운데 흰색 5각 별 (꼭짓점 살짝 둥글림) + 옅은 그림자
  · 오른쪽 위 골드 4꼭지 반짝임, 왼쪽 아래 핑크 하트 (앱 UI 팔레트 #FFC83D / #FF5FA2)

출력: apple-touch-icon.png(180) icon-192.png icon-512.png icon-maskable.png(512) favicon.png(64)
실행: python3 tools/make_icons.py
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

S = 2048  # 마스터 해상도 (512 대비 4배 슈퍼샘플링 → LANCZOS 다운스케일)

C_TOP = (0x43, 0x38, 0xCA)   # #4338ca
C_BOT = (0x7C, 0x3A, 0xED)   # #7c3aed
GOLD = (0xFF, 0xC8, 0x3D)    # #FFC83D
PINK = (0xFF, 0x5F, 0xA2)    # #FF5FA2


# ────────────────────────────── 배경
def gradient(size=S, angle_deg=135):
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    a = math.radians(angle_deg)
    t = xx * math.cos(a) + yy * math.sin(a)
    t = (t - t.min()) / (t.max() - t.min())
    t = t ** 0.95
    out = np.empty((size, size, 3), np.float32)
    for i in range(3):
        out[..., i] = C_TOP[i] + (C_BOT[i] - C_TOP[i]) * t

    # 좌상단 아주 옅은 빛, 우하단 아주 옅은 그늘 (깊이감)
    cx, cy = size * 0.22, size * 0.16
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (size * 0.80)
    out += (np.clip(1.0 - d, 0, 1) ** 2 * 20.0)[..., None]
    vx, vy = size * 1.02, size * 1.04
    dv = np.sqrt((xx - vx) ** 2 + (yy - vy) ** 2) / (size * 0.88)
    out -= (np.clip(1.0 - dv, 0, 1) ** 2 * 14.0)[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


# ────────────────────────────── 도형
def star_points(cx, cy, r_out, r_in, points=5, rot_deg=-90.0):
    pts, step = [], 360.0 / (points * 2)
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(rot_deg + i * step)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rounded_polygon_mask(size, pts, radius, arc_steps=64):
    """꼭짓점을 둥글린 다각형 마스크 — 각 변에 접하는 호를 계산해 이어 그린다."""
    pts = [(float(x), float(y)) for x, y in pts]
    n = len(pts)
    path = []
    for i in range(n):
        p_prev, v, p_next = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
        v1 = (p_prev[0] - v[0], p_prev[1] - v[1])
        v2 = (p_next[0] - v[0], p_next[1] - v[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        u1 = (v1[0] / l1, v1[1] / l1)
        u2 = (v2[0] / l2, v2[1] / l2)
        dot = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
        theta = math.acos(dot)
        if theta < 1e-3 or abs(math.pi - theta) < 1e-3:
            path.append(v)
            continue
        d = min(radius / math.tan(theta / 2.0), l1 * 0.48, l2 * 0.48)
        r = d * math.tan(theta / 2.0)
        t1 = (v[0] + u1[0] * d, v[1] + u1[1] * d)
        t2 = (v[0] + u2[0] * d, v[1] + u2[1] * d)
        bis = (u1[0] + u2[0], u1[1] + u2[1])
        bl = math.hypot(*bis) or 1.0
        bis = (bis[0] / bl, bis[1] / bl)
        off = r / math.sin(theta / 2.0)
        cxx, cyy = v[0] + bis[0] * off, v[1] + bis[1] * off
        a1 = math.atan2(t1[1] - cyy, t1[0] - cxx)
        a2 = math.atan2(t2[1] - cyy, t2[0] - cxx)
        da = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        for k in range(arc_steps + 1):
            a = a1 + da * k / arc_steps
            path.append((cxx + r * math.cos(a), cyy + r * math.sin(a)))
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).polygon(path, fill=255)
    return m


def sparkle_mask(size, cx, cy, r):
    """4꼭지 반짝임."""
    pts, inner = [], r * 0.17
    for i in range(8):
        rr = r if i % 2 == 0 else inner
        a = math.radians(-90 + i * 45)
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def heart_mask(size, cx, cy, w):
    pts, n = [], 720
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + x * w / 32.0, cy + y * w / 32.0))
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def tinted(mask, color):
    lay = Image.new("RGBA", mask.size, tuple(color) + (255,))
    lay.putalpha(mask)
    return lay


# ────────────────────────────── 아이콘
def build(compact=0.0, size=S):
    """compact: 마스커블용 축소 비율(0~1). 0이면 전체 채움."""
    icon = gradient(size)
    k = 1.0 - compact
    cx, cy = size * 0.5, size * 0.5
    r_out = size * 0.315 * k

    # 별 그림자
    pts = star_points(cx, cy, r_out, r_out * 0.435)
    body = rounded_polygon_mask(size, pts, r_out * 0.040)
    shadow = body.filter(ImageFilter.GaussianBlur(size * 0.016))
    shadow = Image.eval(shadow, lambda v: int(v * 0.20))
    icon = Image.alpha_composite(
        icon, tinted(ImageChops.offset(shadow, 0, int(size * 0.010)), (40, 18, 88))
    )

    # 별 본체 (흰색, 아랫부분 아주 살짝 차가운 톤)
    star_grad = np.zeros((size, 1, 3), np.uint8)
    for y in range(size):
        q = y / size
        star_grad[y, 0] = (int(255 - 3 * q), int(255 - 3 * q), 255)
    star_img = Image.fromarray(star_grad, "RGB").resize((size, size))
    star_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    star_layer.paste(star_img, (0, 0), body)
    icon = Image.alpha_composite(icon, star_layer)

    # 골드 반짝임 (오른쪽 위)
    sx, sy = cx + size * 0.272 * k, cy - size * 0.262 * k
    sp = sparkle_mask(size, sx, sy, size * 0.080 * k)
    glow = sp.filter(ImageFilter.GaussianBlur(size * 0.018))
    icon = Image.alpha_composite(icon, tinted(Image.eval(glow, lambda v: int(v * 0.38)), GOLD))
    icon = Image.alpha_composite(icon, tinted(sp, GOLD))

    # 핑크 하트 (왼쪽 아래)
    hx, hy = cx - size * 0.262 * k, cy + size * 0.268 * k
    hm = heart_mask(size, hx, hy, size * 0.122 * k)
    icon = Image.alpha_composite(icon, tinted(hm, PINK))

    return icon


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    full = build()
    maskable = build(compact=0.20)  # 안드로이드 원형 크롭 안전영역 확보

    jobs = [
        ("apple-touch-icon.png", 180, full),
        ("icon-192.png", 192, full),
        ("icon-512.png", 512, full),
        ("icon-maskable.png", 512, maskable),
        ("favicon.png", 64, full),
    ]
    for name, px, src in jobs:
        img = src.resize((px, px), Image.LANCZOS)
        path = os.path.join(outdir, name)
        img.save(path, optimize=True)
        print(f"{name:22s} {img.size[0]:>4}x{img.size[1]:<4} {os.path.getsize(path):>7} bytes")


if __name__ == "__main__":
    main()
