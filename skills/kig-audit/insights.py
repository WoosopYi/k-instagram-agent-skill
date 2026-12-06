#!/usr/bin/env python3
"""
insights.py - 내 게시물 인사이트를 표로 받아 사후 점검(post-mortem)을 계산한다.

원본 kig-audit(ig-audit)는 방법만 말했다. 이 도구는 그 계산을 대신 한다. 엑셀이나 구글
시트에 게시물마다 한 줄씩 인사이트 숫자를 적어 CSV로 저장하면 된다. 한국어 열 이름도 되고,
엑셀이 저장한 UTF-8 BOM이나 CP949(한국어 Windows) 파일도 읽는다.

계산하는 것
  평소 대비 배수   조회수 ÷ 내 게시물 조회수 중앙값. 진짜로 터졌는지, 평소 하루였는지.
  공유율          공유(보내기) ÷ 도달. 얻을 수 있는 가장 강한 신호다.
  저장률          저장 ÷ 도달.
  팔로우 전환율    팔로우 ÷ 도달. 프로필이 관심을 팔로우로 바꿨는지.
  3초 유지율       100 - 건너뛰기 비율(%), 또는 직접 적은 3초 유지율. 훅의 성적표다.
  비팔로워 비율    도달 중 팔로워가 아닌 사람의 비율. 밖으로 퍼졌는지.

그리고 형식(릴스/캐러셀/사진), 훅 공식, 길이 구간별로 평균 배수를 비교하고, 표본이 얼마나
되는지 정직하게 말한다. 원본의 핵심 구분도 계산한다. 조회는 되는데 팔로우가 없으면
프로필 문제, 조회가 안 되면 훅 문제다.

사용법
  python3 insights.py --template > ~/.k-instagram/insights.csv   # 빈 표 만들기
  python3 insights.py ~/.k-instagram/insights.csv
  python3 insights.py insights.csv --out ~/.k-instagram/audit.md
  python3 insights.py insights.csv --json
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kig_text as kt  # noqa: E402

COLUMNS = [
    ("title", ["title", "제목", "게시물", "post", "id", "이름"]),
    ("date", ["date", "날짜", "게시일", "올린 날"]),
    ("type", ["type", "형식", "포맷", "format", "종류"]),
    ("formula", ["formula", "공식", "훅 공식", "훅공식", "hook formula"]),
    ("length", ["length", "길이", "길이(초)", "초", "seconds"]),
    ("views", ["views", "조회수", "재생수", "plays"]),
    ("reach", ["reach", "도달", "도달한 계정", "accounts reached"]),
    ("likes", ["likes", "좋아요"]),
    ("comments", ["comments", "댓글"]),
    ("saves", ["saves", "저장"]),
    ("shares", ["shares", "sends", "공유", "보내기"]),
    ("follows", ["follows", "팔로우", "팔로우 수", "새 팔로워"]),
    ("avg_watch", ["avg_watch", "평균 시청 시간", "평균시청시간", "average watch time"]),
    ("skip_rate", ["skip_rate", "건너뛰기 비율", "건너뛰기", "skip rate"]),
    ("hold_3s", ["hold_3s", "3초 유지율", "3초유지율", "hold at 3s"]),
    ("nonfollower_pct", ["nonfollower_pct", "비팔로워 비율", "팔로워가 아닌 사람", "non-follower %", "nonfollowers"]),
]
TEMPLATE_HEADER = ["제목", "날짜", "형식", "공식", "길이(초)", "조회수", "도달", "좋아요", "댓글", "저장",
                   "공유", "팔로우", "평균 시청 시간", "건너뛰기 비율", "비팔로워 비율"]
TYPE_ALIASES = {"릴스": "릴스", "reel": "릴스", "reels": "릴스", "캐러셀": "캐러셀", "carousel": "캐러셀",
                "슬라이드": "캐러셀", "사진": "사진", "photo": "사진", "image": "사진", "이미지": "사진"}


def canon(col):
    c = col.strip().lower()
    for key, names in COLUMNS:
        if c in [n.lower() for n in names]:
            return key
    return c


def num(cell):
    if cell is None:
        return None
    s = str(cell).strip().replace(",", "").replace("%", "")
    if not s:
        return None
    m = re.match(r"^(-?[\d.]+)\s*(만|천|k|K|m|M)?", s)
    if not m:
        mm = re.match(r"^(\d+):(\d+)$", s)  # '0:12' 같은 시간 표기
        return float(mm.group(1)) * 60 + float(mm.group(2)) if mm else None
    mult = {"만": 1e4, "천": 1e3, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(m.group(2) or "", 1)
    return float(m.group(1)) * mult


def read_rows(path):
    text = kt.read_text(path)
    sample = text[:2000]
    delim = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows_raw = [r for r in reader if any(c.strip() for c in r)]
    if not rows_raw:
        return []
    head = [canon(c) for c in rows_raw[0]]
    rows = []
    for i, cells in enumerate(rows_raw[1:], 1):
        cells += [""] * (len(head) - len(cells))
        r = dict(zip(head, cells))
        out = {"title": (r.get("title") or f"{i}번 게시물").strip(), "date": (r.get("date") or "").strip()}
        t = (r.get("type") or "").strip().lower()
        out["type"] = TYPE_ALIASES.get(t, r.get("type", "").strip() or "?")
        out["formula"] = (r.get("formula") or "").strip() or "?"
        for k in ("length", "views", "reach", "likes", "comments", "saves", "shares", "follows",
                  "avg_watch", "skip_rate", "hold_3s", "nonfollower_pct"):
            out[k] = num(r.get(k))
        if out["views"] is None and out["reach"] is None:
            continue
        rows.append(out)
    return rows


def length_band(sec):
    if sec is None:
        return "?"
    if sec < 15:
        return "15초 미만"
    if sec < 30:
        return "15~30초"
    if sec < 60:
        return "30~60초"
    return "60초 이상"


def rate(a, b):
    return a / b if a is not None and b else None


def analyse(rows):
    base_key = "views" if any(r["views"] for r in rows) else "reach"
    base_vals = [r[base_key] for r in rows if r[base_key]]
    baseline = statistics.median(base_vals) if base_vals else None
    for r in rows:
        v = r[base_key]
        r["outlier"] = round(v / baseline, 2) if v and baseline else None
        reach = r["reach"] or r["views"]
        r["share_rate"] = rate(r["shares"], reach)
        r["save_rate"] = rate(r["saves"], reach)
        r["follow_rate"] = rate(r["follows"], reach)
        if r["hold_3s"] is not None:
            r["hold"] = r["hold_3s"]
        elif r["skip_rate"] is not None:
            r["hold"] = 100 - r["skip_rate"]
        else:
            r["hold"] = None
        r["band"] = length_band(r["length"])

    ranked = sorted(rows, key=lambda r: -(r["outlier"] or 0))
    k = min(5, max(1, len(ranked) // 2))
    top, bottom = ranked[:k], ranked[-k:] if len(ranked) > k else []

    def mean_of(items, key):
        vals = [i[key] for i in items if i.get(key) is not None]
        return statistics.mean(vals) if vals else None

    def groups(key):
        g = {}
        for r in rows:
            g.setdefault(r[key], []).append(r)
        out = []
        for name, items in g.items():
            out.append({"group": name, "n": len(items), "mean_outlier": mean_of(items, "outlier"),
                        "mean_share_rate": mean_of(items, "share_rate")})
        return sorted(out, key=lambda x: -(x["mean_outlier"] or 0))

    follow_med = statistics.median([r["follow_rate"] for r in rows if r["follow_rate"] is not None] or [0])
    nf_med = statistics.median([r["nonfollower_pct"] for r in rows if r["nonfollower_pct"] is not None] or [0])
    diagnoses = []
    for r in rows:
        if r["outlier"] is not None and r["outlier"] < 0.7:
            why = "조회가 평소보다 낮다. 훅 문제다"
            if r["hold"] is not None:
                why += f" (3초 유지율 {r['hold']:.0f}%)"
            diagnoses.append({"title": r["title"], "kind": "훅", "detail": why})
        elif (r["nonfollower_pct"] is not None and r["nonfollower_pct"] >= nf_med and nf_med
              and r["follow_rate"] is not None and follow_med and r["follow_rate"] < follow_med * 0.5):
            diagnoses.append({"title": r["title"], "kind": "프로필",
                              "detail": "밖으로는 퍼졌는데 팔로우로 이어지지 않았다. 훅이 아니라 프로필 문제다 (kig-profile)"})

    holds_top, holds_bottom = mean_of(top, "hold"), mean_of(bottom, "hold")
    return {
        "n": len(rows), "baseline_key": "조회수" if base_key == "views" else "도달",
        "baseline": baseline, "posts": ranked, "top": top, "bottom": bottom,
        "by_type": groups("type"), "by_formula": groups("formula"), "by_length": groups("band"),
        "hold_top": holds_top, "hold_bottom": holds_bottom,
        "diagnoses": diagnoses,
    }


def confidence(n):
    if n < 10:
        return f"게시물 {n}개로는 패턴을 말할 수 없다. 기록을 쌓는다."
    if n < 30:
        return f"게시물 {n}개. 약한 신호다. 두세 번 더 같은 결과가 나오면 믿는다."
    return f"게시물 {n}개. 패턴을 말할 수 있는 양이다."


def pct(x, digits=1):
    return "-" if x is None else f"{x * 100:.{digits}f}%"


def render(a, out=sys.stdout):
    base = f"{a['baseline']:,.0f}" if a["baseline"] else "?"
    print(f"\n사후 점검 · 게시물 {a['n']}개 · 기준 {a['baseline_key']} 중앙값 {base}", file=out)
    print("=" * 78, file=out)

    def line(r):
        mult = f"{r['outlier']:.1f}배" if r["outlier"] is not None else "?"
        hold = f"3초 {r['hold']:.0f}%" if r["hold"] is not None else ""
        return (f"  {mult:>6}  {kt.pad_to_width(kt.cut_by_width(r['title'], 26), 26)} {kt.pad_to_width(r['type'], 7)} "
                f"공유율 {pct(r['share_rate']):>6}  저장률 {pct(r['save_rate']):>6}  "
                f"팔로우 {pct(r['follow_rate'], 2):>6}  {hold}")

    print("평소 대비 상위", file=out)
    for r in a["top"]:
        print(line(r), file=out)
    if a["bottom"]:
        print("\n평소 대비 하위", file=out)
        for r in a["bottom"]:
            print(line(r), file=out)

    def show(title, gs):
        rows = [g for g in gs if g["group"] not in ("?", "")]
        if not rows:
            return
        print(f"\n{title}", file=out)
        for g in rows:
            m = f"{g['mean_outlier']:.2f}배" if g["mean_outlier"] is not None else "?"
            note = "  (표본 부족)" if g["n"] < 3 else ""
            print(f"  {kt.pad_to_width(str(g['group']), 18)} {g['n']:>3}개  평균 {m:>7}  "
                  f"공유율 {pct(g['mean_share_rate']):>6}{note}", file=out)

    show("형식별", a["by_type"])
    show("훅 공식별", a["by_formula"])
    show("길이별", a["by_length"])

    print("\n데이터가 말하는 것", file=out)
    if a["hold_top"] is not None and a["hold_bottom"] is not None:
        gap = a["hold_top"] - a["hold_bottom"]
        verdict = "훅이 갈랐다. 첫 2초부터 고친다." if gap >= 10 else "3초 유지율 차이는 작다. 훅보다 중간과 주제를 본다."
        print(f"  - 3초 유지율: 상위 {a['hold_top']:.0f}% / 하위 {a['hold_bottom']:.0f}%. {verdict}", file=out)
    else:
        print("  - 3초 유지율(또는 건너뛰기 비율)이 없다. 릴스 인사이트에서 옮겨 적으면 훅을 따로 볼 수 있다.", file=out)
    for d in a["diagnoses"][:6]:
        print(f"  - [{d['kind']}] {d['title']}: {d['detail']}", file=out)
    print("  - 요일과 시간은 마지막에 본다. 원인인 경우가 거의 없다.", file=out)
    print(f"\n  {confidence(a['n'])}\n", file=out)


def to_markdown(a):
    lines = ["# 사후 점검", "", confidence(a["n"]), "", "| 배수 | 게시물 | 형식 | 공유율 | 저장률 | 팔로우 전환 | 3초 유지 |",
             "|---|---|---|---|---|---|---|"]
    for r in a["posts"]:
        mult = f"{r['outlier']:.1f}배" if r["outlier"] is not None else "?"
        hold = f"{r['hold']:.0f}%" if r["hold"] is not None else "-"
        lines.append(f"| {mult} | {r['title']} | {r['type']} | {pct(r['share_rate'])} | {pct(r['save_rate'])} | "
                     f"{pct(r['follow_rate'], 2)} | {hold} |")
    lines += ["", "## 진단", ""] + [f"- [{d['kind']}] {d['title']}: {d['detail']}" for d in a["diagnoses"]]
    return "\n".join(lines) + "\n"


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="내 게시물 인사이트로 사후 점검을 계산한다.")
    ap.add_argument("input", nargs="?", default="-", help="CSV 또는 TSV 파일, 또는 -")
    ap.add_argument("--template", action="store_true", help="빈 표(CSV 머리줄)를 출력한다")
    ap.add_argument("--out", help="점검 결과를 마크다운으로도 쓴다 (예: ~/.k-instagram/audit.md)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.template:
        print(",".join(TEMPLATE_HEADER))
        return
    rows = read_rows(args.input)
    if not rows:
        print("쓸 수 있는 줄이 없다. 조회수나 도달 열이 있는 CSV가 필요하다. --template으로 빈 표를 만든다.",
              file=sys.stderr)
        sys.exit(2)
    a = analyse(rows)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False, default=str))
    else:
        render(a)
    if args.out:
        path = os.path.expanduser(args.out)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(to_markdown(a))
        print(f"{path}에 썼다", file=sys.stderr)


if __name__ == "__main__":
    main()
