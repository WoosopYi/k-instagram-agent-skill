#!/usr/bin/env python3
"""
swipe.py - 모아 온 릴스를 '그 계정 평소 대비 몇 배'로 순위를 매기고, 각 훅이 쓴 공식을
짚고, 참고 파일(스와이프 파일)을 쓴다.

이 도구의 요점은 하나다. 조회수 자체는 증거가 아니다. 팔로워 200만 계정의 40만 회는
조용한 하루였고, 팔로워 4천 계정의 40만 회는 무언가를 찾은 것이다. 그 계정 평소
조회수(중앙값) 대비 배수로 봐야 따라 할 만한 것이 보인다.

입력은 직접 보면서 채우는 탭 구분 파일(TSV)이다. 첫 줄에 열 이름을 쓴다. 한국어
열 이름도 된다.

    account   followers   median   views    hook
    계정       팔로워       중앙값    조회수    훅
    @cafe_a   4800        1100     41200    아직도 원두를 1kg씩 사세요?

median(중앙값)은 그 계정 최근 릴스 12개쯤의 가운데 조회수다. 없으면 팔로워 수로
대신하고 그렇다고 알려 준다. hook(훅)은 첫 말이나 첫 화면 문구를 그대로 옮긴다.

사용법
  python3 swipe.py captured.tsv
  python3 swipe.py captured.tsv --out ~/.k-instagram/swipe.md
  python3 swipe.py captured.tsv --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kig_text as kt  # noqa: E402

HOOKS = os.path.join(HERE, "..", "kig-reel", "hooks.json")
ALIASES = {
    "account": ["account", "계정", "핸들", "handle"],
    "followers": ["followers", "팔로워", "팔로워수", "팔로워 수"],
    "median": ["median", "중앙값", "평소", "평소조회수", "평소 조회수"],
    "views": ["views", "조회수", "재생수", "plays"],
    "hook": ["hook", "훅", "첫줄", "첫 줄", "첫마디"],
    "length": ["length", "길이", "초"],
}

try:  # 선택: 훅 점수도 매긴다
    sys.path.insert(0, os.path.join(HERE, "..", "kig-reel"))
    from hookscore import run as score_hook  # noqa: E402
except Exception:  # kig-viral만 따로 복사한 경우
    score_hook = None


def load_formulas(path):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        return None
    by_id = {h["id"]: h for h in d["hooks"]}
    ko = [(i, by_id[i]["name"], re.compile(by_id[i]["match"], re.IGNORECASE))
          for i in d.get("classify_order") or sorted(by_id) if i in by_id and by_id[i].get("match")]
    en = [(i, by_id[i].get("name_en") or by_id[i]["name"], re.compile(by_id[i]["match_en"], re.IGNORECASE))
          for i in d.get("classify_order_en") or sorted(by_id) if i in by_id and by_id[i].get("match_en")]
    return {"ko": ko, "en": en}


def classify(hook, formulas):
    if not formulas:
        return None, "미분류"
    for fid, name, pattern in formulas[kt.lang_of(hook)]:
        if pattern.search(hook):
            return fid, name
    return None, "미분류"


def canon(col):
    c = col.strip().lower().replace("_", " ")
    for key, names in ALIASES.items():
        if c in [n.lower() for n in names]:
            return key
    return c


def to_int(cell):
    """'4.8만', '12,300', '1.2k' 같은 표기도 숫자로."""
    if cell is None:
        return None
    s = str(cell).strip().replace(",", "")
    if not s:
        return None
    m = re.match(r"^([\d.]+)\s*(만|천|억|k|K|m|M)?", s)
    if not m:
        return None
    n = float(m.group(1))
    mult = {"만": 1e4, "천": 1e3, "억": 1e8, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(m.group(2) or "", 1)
    return int(round(n * mult))


def read_rows(path):
    lines = [l for l in kt.read_text(path).splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lines:
        return []
    head = [canon(c) for c in lines[0].split("\t")]
    if "views" in head and "hook" in head:
        cols, body = head, lines[1:]
    else:
        cols, body = ["account", "followers", "views", "hook"], lines
    rows = []
    for line in body:
        cells = line.split("\t")
        cells += [""] * (len(cols) - len(cells))
        r = dict(zip(cols, [c.strip() for c in cells]))
        r["views"] = to_int(r.get("views")) or 0
        for k in ("followers", "median", "length"):
            r[k] = to_int(r.get(k))
        if r["views"] and r.get("hook"):
            rows.append(r)
    return rows


def hook_seconds(hook):
    return round(kt.spoken_seconds(hook), 1)


def analyse(rows, formulas):
    used_median = any(r.get("median") for r in rows)
    for r in rows:
        base = r.get("median") or r.get("followers") or 0
        r["baseline"] = base
        r["outlier"] = round(r["views"] / base, 2) if base else None
        r["formula_id"], r["formula"] = classify(r["hook"], formulas)
        r["seconds"] = hook_seconds(r["hook"])
        if score_hook:
            _, overall, verdict, _ = score_hook(r["hook"])
            r["hook_score"], r["hook_verdict"] = round(overall, 1), verdict
        else:
            r["hook_score"], r["hook_verdict"] = None, None
    ranked = sorted(rows, key=lambda r: -(r["outlier"] or 0))
    third = max(1, len(ranked) // 3)
    top, bottom = ranked[:third], ranked[-third:]

    def med(items, key):
        vals = [i[key] for i in items if i.get(key) is not None]
        return round(statistics.median(vals), 1) if vals else None

    counts, counts_bottom = {}, {}
    for r in top:
        counts[r["formula"]] = counts.get(r["formula"], 0) + 1
    for r in bottom:
        counts_bottom[r["formula"]] = counts_bottom.get(r["formula"], 0) + 1
    return {
        "baseline": "계정 중앙값" if used_median else "팔로워 수",
        "n": len(ranked),
        "accounts": len({r.get("account", "") for r in ranked}),
        "reels": ranked,
        "top_formulas": sorted(counts.items(), key=lambda kv: -kv[1]),
        "bottom_formulas": sorted(counts_bottom.items(), key=lambda kv: -kv[1]),
        "top_hook_score": med(top, "hook_score"),
        "bottom_hook_score": med(bottom, "hook_score"),
        "top_seconds": med(top, "seconds"),
        "bottom_seconds": med(bottom, "seconds"),
        "unclassified": sum(1 for r in ranked if r["formula"] == "미분류"),
    }


def confidence(n, accounts):
    if n < 12:
        return f"{n}개는 아무것도 말해 주지 않는다. 더 모은다."
    if n < 30 or accounts < 4:
        return f"{n}개, 계정 {accounts}곳. 약한 신호다. 결론은 아직 이르다."
    return f"{n}개, 계정 {accounts}곳. 무언가를 말할 수 있는 양이다."


def render(a, out=sys.stdout):
    head = f"참고 릴스 · {a['n']}개 · 계정 {a['accounts']}곳 · 기준: {a['baseline']}"
    print("\n" + head, file=out)
    print("=" * 78, file=out)
    for r in a["reels"]:
        mult = f"{r['outlier']:.1f}배" if r["outlier"] else "   ?"
        score = f"{r['hook_score']:.0f}" if r["hook_score"] is not None else " -"
        fid = f"#{r['formula_id']:<2}" if r["formula_id"] else "-  "
        print(f"  {mult:>7}  훅 {score:>3}  {fid} {kt.pad_to_width(r['formula'][:14], 18)} "
              f"{kt.pad_to_width(r.get('account', '')[:16], 16)} {r['views']:>10,}", file=out)
        print(f"           \"{kt.cut_by_width(r['hook'], 90)}\"", file=out)
    print("-" * 78, file=out)
    print("이번 묶음에서 통한 것", file=out)
    if a["top_formulas"]:
        print("  상위 1/3의 공식:   " + ", ".join(f"{n} {c}개" for n, c in a["top_formulas"][:4]), file=out)
    if a["bottom_formulas"]:
        print("  하위 1/3의 공식:   " + ", ".join(f"{n} {c}개" for n, c in a["bottom_formulas"][:4]), file=out)
    if a["top_hook_score"] is not None:
        print(f"  훅 점수 중앙값:    상위 {a['top_hook_score']:.0f} / 하위 {a['bottom_hook_score']:.0f}", file=out)
    print(f"  훅 길이 중앙값:    상위 {a['top_seconds']}초 / 하위 {a['bottom_seconds']}초", file=out)
    print(f"  미분류:            {a['n']}개 중 {a['unclassified']}개. 직접 읽는다. "
          "아직 없는 공식이 거기 숨어 있다.", file=out)
    print(f"\n  {confidence(a['n'], a['accounts'])}\n", file=out)


def to_markdown(a):
    lines = ["# 참고 릴스 (스와이프 파일)", "",
             f"{a['accounts']}개 계정의 릴스 {a['n']}개. {a['baseline']} 대비 배수로 순위를 매겼다.", "",
             confidence(a["n"], a["accounts"]), ""]
    for r in a["reels"]:
        mult = f"{r['outlier']:.1f}배" if r["outlier"] else "?"
        lines += [f"## {mult}  {r['formula']}  ({r.get('account', '')})",
                  f"- 조회수 {r['views']:,} / 기준 {r['baseline']:,}" if r["baseline"] else f"- 조회수 {r['views']:,}",
                  f"- 훅 점수 {r['hook_score']}, 말하면 약 {r['seconds']}초",
                  f"- 훅: \"{r['hook']}\"", ""]
    return "\n".join(lines) + "\n"


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="모아 온 릴스를 평소 대비 배수로 순위 매긴다.")
    ap.add_argument("input", nargs="?", default="-", help="TSV 파일, 또는 -")
    ap.add_argument("--hooks", default=HOOKS, help="kig-reel/hooks.json 경로")
    ap.add_argument("--out", help="참고 파일을 마크다운으로도 쓴다 (예: ~/.k-instagram/swipe.md)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rows = read_rows(args.input)
    if not rows:
        print("쓸 수 있는 줄이 없다. 적어도 조회수(views)와 훅(hook) 열이 있는 탭 구분 파일이 필요하다.",
              file=sys.stderr)
        sys.exit(2)
    formulas = load_formulas(args.hooks)
    a = analyse(rows, formulas)
    if not formulas:
        print("알림: hooks.json을 찾지 못해 공식 이름을 붙이지 않았다. --hooks로 경로를 준다.", file=sys.stderr)
    if score_hook is None:
        print("알림: hookscore.py를 불러오지 못해 훅 점수를 건너뛰었다.", file=sys.stderr)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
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
