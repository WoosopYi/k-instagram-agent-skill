#!/usr/bin/env python3
"""
safezone.py - 릴스·스토리·피드 안전 영역 가이드 이미지(투명 PNG)를 만든다.

CapCut, Canva, 프리미어, 키노트 위에 맨 위 레이어로 얹어 두고 편집한다. 글자와 로고를
초록 테두리 안에 두면 인스타그램 화면 요소에 가리지 않는다.

  빨강   인스타그램 화면 요소가 덮는 곳 (계정 이름, 캡션, 음원, 좋아요·댓글·공유 버튼, 답장 칸)
  노랑   프로필 그리드(3:4)에서 잘리는 곳. 릴스 커버와 1:1·4:5 사진의 표지 글자는 여기를 피한다
  초록   글자를 두어도 되는 곳

값은 보수적으로 잡은 어림값이다. 인스타그램 화면은 앱 버전, 기기, 계정 종류에 따라 조금씩
바뀐다. 처음 한 번은 내 휴대폰으로 올려 보고 확인한다.

사용법
  python3 safezone.py reel                    # reel-safezone.png
  python3 safezone.py story -o story.png
  python3 safezone.py --all -o ./guides       # 모든 가이드를 폴더에

표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
import zlib

RED = (230, 57, 70, 96)
YELLOW = (255, 196, 0, 110)
GREEN = (34, 170, 90, 255)
CLEAR = (0, 0, 0, 0)

# (가로, 세로, 빨강 영역들, 노랑 영역들, 초록 테두리). 영역은 (x0, y0, x1, y1).
GUIDES = {
    "reel": {
        "size": (1080, 1920),
        "red": [(0, 0, 1080, 250), (0, 1440, 1080, 1920), (870, 960, 1080, 1440),
                (0, 250, 60, 1440), (1020, 250, 1080, 960)],
        "yellow": [(0, 0, 1080, 240), (0, 1680, 1080, 1920)],
        "green": (60, 250, 870, 1440),
        "note": "릴스 1080×1920. 위 250px, 아래 480px, 좌우 60px를 비우고, 화면 아래쪽 절반(y 960부터)은 오른쪽 210px"
                "(좋아요·댓글·공유 버튼 줄)도 비운다. 초록 테두리는 어디서나 안전한 곳이고, 그 오른쪽 위 회색 칸도 쓸 수 있다. "
                "프로필 그리드는 가운데 3:4(위아래 240px 잘림)만 보여 준다.",
    },
    "story": {
        "size": (1080, 1920),
        "red": [(0, 0, 1080, 250), (0, 1600, 1080, 1920), (0, 250, 60, 1600), (1020, 250, 1080, 1600)],
        "yellow": [],
        "green": (60, 250, 1020, 1600),
        "note": "스토리 1080×1920. 위 250px(계정 줄), 아래 320px(답장 칸), 좌우 60px를 비운다.",
    },
    "feed34": {
        "size": (1080, 1440),
        "red": [],
        "yellow": [],
        "green": (60, 60, 1020, 1380),
        "note": "피드 3:4 1080×1440. 프로필 그리드에 그대로 보인다. 가장자리 60px만 비운다.",
    },
    "feed45": {
        "size": (1080, 1350),
        "red": [],
        "yellow": [(0, 0, 34, 1350), (1046, 0, 1080, 1350)],
        "green": (94, 60, 986, 1290),
        "note": "피드 4:5 1080×1350. 그리드(3:4)에서 좌우 34px씩 잘린다.",
    },
    "feed11": {
        "size": (1080, 1080),
        "red": [],
        "yellow": [(0, 0, 135, 1080), (945, 0, 1080, 1080)],
        "green": (195, 60, 885, 1020),
        "note": "피드 1:1 1080×1080. 그리드(3:4)에서 좌우 135px씩 잘린다. 표지 글자는 가운데에 둔다.",
    },
}


def blend(base, top):
    """top(RGBA)을 base 위에 얹는다. 둘 다 0~255."""
    ta = top[3] / 255
    ba = base[3] / 255
    a = ta + ba * (1 - ta)
    if a == 0:
        return CLEAR
    rgb = [round((top[i] * ta + base[i] * ba * (1 - ta)) / a) for i in range(3)]
    return (rgb[0], rgb[1], rgb[2], round(a * 255))


def inside(x, y, r):
    return r[0] <= x < r[2] and r[1] <= y < r[3]


def pixel(x, y, g):
    c = CLEAR
    for r in g["red"]:
        if inside(x, y, r):
            c = blend(c, RED)
            break
    for r in g["yellow"]:
        if inside(x, y, r):
            c = blend(c, YELLOW)
            break
    gx0, gy0, gx1, gy1 = g["green"]
    t = 4
    on_edge = (gx0 - t <= x < gx1 + t and gy0 - t <= y < gy1 + t) and not (
        gx0 <= x < gx1 and gy0 <= y < gy1)
    if on_edge:
        c = GREEN
    return c


def render_png(g):
    w, h = g["size"]
    # 같은 구성의 줄은 한 번만 계산한다.
    xs = sorted({0, w} | {v for r in g["red"] + g["yellow"] for v in (r[0], r[2])} |
                {g["green"][0] - 4, g["green"][0], g["green"][2], g["green"][2] + 4})
    xs = [x for x in xs if 0 <= x <= w]
    cache, raw = {}, bytearray()
    ys = sorted({0, h} | {v for r in g["red"] + g["yellow"] for v in (r[1], r[3])} |
                {g["green"][1] - 4, g["green"][1], g["green"][3], g["green"][3] + 4})
    ys = [y for y in ys if 0 <= y <= h]
    for y in range(h):
        key = next(i for i in range(len(ys) - 1) if ys[i] <= y < ys[i + 1])
        row = cache.get(key)
        if row is None:
            row = bytearray()
            for i in range(len(xs) - 1):
                x0, x1 = xs[i], xs[i + 1]
                row += bytes(pixel(x0, y, g)) * (x1 - x0)
            row = bytes(row)
            cache[key] = row
        raw += b"\x00" + row

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def main():
    for name in ("stdout", "stderr"):
        try:
            getattr(sys, name).reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="인스타그램 안전 영역 가이드 PNG를 만든다.")
    ap.add_argument("kind", nargs="?", choices=sorted(GUIDES), help="reel, story, feed34, feed45, feed11")
    ap.add_argument("--all", action="store_true", help="모든 가이드를 만든다")
    ap.add_argument("-o", "--out", help="파일 경로(하나) 또는 폴더(--all)")
    args = ap.parse_args()
    if not args.kind and not args.all:
        ap.error("종류를 고르거나 --all을 준다")

    kinds = sorted(GUIDES) if args.all else [args.kind]
    folder = args.out if args.all else None
    if folder:
        os.makedirs(folder, exist_ok=True)
    for k in kinds:
        path = (os.path.join(folder, f"{k}-safezone.png") if folder
                else (args.out or f"{k}-safezone.png"))
        with open(path, "wb") as fh:
            fh.write(render_png(GUIDES[k]))
        print(f"{path}  {GUIDES[k]['note']}")
    print("빨강: 화면 요소가 덮는 곳 · 노랑: 프로필 그리드에서 잘리는 곳 · 초록 테두리 안: 글자를 두는 곳")


if __name__ == "__main__":
    main()
