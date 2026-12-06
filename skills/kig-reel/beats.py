#!/usr/bin/env python3
"""
beats.py - 릴스 대본을 촬영 전에 시간표(비트 시트)로 바꾼다.

한 줄이 한 비트(장면)다. 줄마다 걸리는 시간을 어림해 타임코드로 쌓고, 편집에서
릴스를 죽이는 것들을 짚는다.
  - 3초를 넘기는 훅
  - 4초 넘게 같은 화면에 머무는 비트
  - 확인할 수 있는 것(숫자, 이름)이 없는 비트가 세 개 이상 이어짐
  - 마지막에 요청(댓글, 저장, 팔로우)이 없음
  - 마지막 줄이 첫 줄의 말을 되받지 않음(다시보기 고리)

두 가지 방식이 있다.
  말하는 릴스(기본)  목소리나 내레이션. 한국어는 분당 330음절(초당 5.5음절), 영어는
                    분당 165단어로 어림한다. 자기 녹음으로 한 번 재서 --spm, --wpm을
                    맞추면 정확해진다.
  말없는 릴스(--silent)  자막·화면 문구만 있는 릴스. 화면 글자를 읽는 시간으로 잰다.
                    한국어는 초당 12자(공백 제외)를 편하게 읽히는 상한으로 쓰고,
                    화면을 훑는 0.6초를 더한다. 한 장면은 최소 1.5초 보여 준다.

시간은 어림값이다. 편집 계획을 세우기에는 충분하고, 실제 녹음을 대신하지는 못한다.

사용법
  python3 beats.py script.txt
  python3 beats.py script.txt --target 30
  python3 beats.py cards.txt --silent --target 15
  python3 beats.py script.txt --spm 360 --json
  pbpaste | python3 beats.py -
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kig_text as kt  # noqa: E402

HOOK_WINDOW = 3.0     # 초. 이 안에 엄지가 결정한다.
MAX_BEAT = 4.0        # 초. 화면 변화 없이 한 생각에 머무는 상한.
ABSTRACT_RUN = 3      # 확인할 것이 없는 비트가 이만큼 이어지면 짚는다.
MIN_CARD = 1.5        # 초. 말없는 릴스에서 한 장면을 보여 주는 최소 시간.
GLANCE = 0.6          # 초. 글자를 읽기 전에 화면을 훑는 시간.

ASK_RE = re.compile(
    r"(댓글|저장|공유|팔로우|프로필|링크|DM|디엠|남겨|눌러|구독|신청|예약|문의|"
    r"comment|save|share|follow|link in bio|dm me)", re.IGNORECASE)
STOP_EN = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "for",
    "with", "that", "this", "it", "is", "are", "was", "were", "be", "been",
    "you", "your", "i", "my", "me", "we", "our", "they", "them", "he", "she",
    "so", "just", "not", "no", "do", "did", "does", "have", "has", "had",
    "will", "can", "at", "as", "by", "from", "out", "up", "off", "one", "all",
}
STOP_KO = {"그리고", "그래서", "하지만", "그런데", "이제", "정말", "진짜", "너무", "그냥",
           "이거", "이건", "이게", "저는", "제가", "여러분", "오늘", "지금", "다시", "바로",
           "있습니다", "합니다", "했습니다", "입니다", "있어요", "해요", "했어요"}


def tc(seconds):
    m, s = divmod(seconds, 60)
    return f"{int(m)}:{s:04.1f}"


def duration(line, silent, sps, wpm, cps):
    if silent:
        return max(MIN_CARD, kt.reading_seconds(line, cps_ko=cps) + GLANCE)
    return kt.spoken_seconds(line, sps=sps, wpm=wpm)


def split_beats(raw, silent, sps, wpm, cps):
    """한 줄이 한 비트다. 너무 긴 줄은 문장 끝에서 나눈다."""
    beats = []
    for line in (l.strip() for l in raw.splitlines()):
        if not line:
            continue
        if duration(line, silent, sps, wpm, cps) <= MAX_BEAT * 1.5:
            beats.append(line)
            continue
        buf = ""
        for part in kt.sentences(line):
            cand = f"{buf} {part}".strip()
            if buf and duration(cand, silent, sps, wpm, cps) > MAX_BEAT:
                beats.append(buf)
                buf = part
            else:
                buf = cand
        if buf:
            beats.append(buf)
    return beats


def key_terms(text):
    """되받기(고리) 비교용 핵심 낱말: 조사를 뗀 두 글자 이상 어절, 숫자."""
    out = set()
    for tok in kt.eojeol(text):
        if re.search(r"\d", tok):
            out.add(re.sub(r"[^\d.,]", "", tok).strip(".,") or tok)
            continue
        if kt.lang_of(tok) == "en":
            w = tok.lower()
            if w not in STOP_EN and len(w) > 2:
                out.add(w)
            continue
        stem = kt.strip_josa(tok)
        if len(stem) >= 2 and stem not in STOP_KO:
            out.add(stem)
    return out


def analyse(raw, silent=False, spm=330.0, wpm=165.0, cps=12.0, target=None):
    sps = spm / 60.0
    beats = split_beats(raw, silent, sps, wpm, cps)
    if not beats:
        return None
    rows, clock = [], 0.0
    for i, text in enumerate(beats):
        dur = duration(text, silent, sps, wpm, cps)
        rows.append({
            "n": i + 1, "start": round(clock, 2), "dur": round(dur, 2), "text": text,
            "concrete": len(kt.concrete_markers(text)), "label": "", "flags": [],
        })
        clock += dur
    total = clock

    for r in rows:
        if r["n"] == 1 or r["start"] + r["dur"] <= HOOK_WINDOW:
            r["label"] = "훅"
    rows[-1]["label"] = "요청" if rows[-1]["label"] != "훅" else "훅/요청"
    half = total / 2
    for r in rows:
        if not r["label"] and r["start"] <= half < r["start"] + r["dur"]:
            r["label"] = "중간"

    notes = []
    if rows[0]["dur"] > HOOK_WINDOW:
        rows[0]["flags"].append(f"훅이 {rows[0]['dur']:.1f}초, {HOOK_WINDOW:.0f}초를 넘는다")
        if silent:
            notes.append(f"첫 장면 글자가 읽는 데 {rows[0]['dur']:.1f}초 걸린다. "
                         f"{int(HOOK_WINDOW * cps)}자 안으로 줄인다.")
        else:
            notes.append(f"1번 비트를 말하는 데 {rows[0]['dur']:.1f}초 걸린다. "
                         f"{int(HOOK_WINDOW * sps)}음절 안으로 줄여야 엄지가 멈춘 사이에 훅이 끝난다.")
    if rows[0]["concrete"] == 0:
        notes.append("1번 비트에 숫자도 이름도 없다. 확인할 것이 없는 훅이 넘겨진다.")

    for r in rows:
        if r["dur"] > MAX_BEAT:
            r["flags"].append(f"한 비트에 {r['dur']:.1f}초")
    long_beats = [r["n"] for r in rows if r["dur"] > MAX_BEAT]
    if long_beats:
        what = "한 장면에 글이 너무 많다. 두 장면으로 나눈다" if silent else \
            "줄을 나누거나 그 사이에 화면을 바꾼다. 멈춘 화면에서 사람들이 나간다"
        notes.append(f"{', '.join(map(str, long_beats))}번 비트가 {MAX_BEAT:.0f}초를 넘는다. {what}.")

    run, start = 0, None
    for r in rows:
        if r["concrete"] == 0:
            run += 1
            start = start if start is not None else r["n"]
            if run == ABSTRACT_RUN:
                notes.append(f"{start}~{r['n']}번 비트에 확인할 것이 없다. 그중 하나에 숫자, 이름, 가격을 넣는다.")
        else:
            run, start = 0, None

    if not ASK_RE.search(rows[-1]["text"]):
        notes.append("마지막 비트에 요청이 없다. 댓글, 저장, 팔로우 중 하나만 분명하게 말한다.")

    loop = sorted(key_terms(rows[0]["text"]) & key_terms(rows[-1]["text"]))
    if loop:
        notes.append(f"고리: 마지막 비트에 훅의 낱말이 다시 나온다({', '.join(loop[:3])}). 다시보기는 공짜 도달이다.")
    else:
        notes.append("고리가 없다. 마지막 비트가 훅의 말을 하나도 되받지 않아 영상이 밋밋하게 끝난다. "
                     "1번 비트의 낱말 하나를 되받으면 다시보기가 붙는다.")

    if target:
        delta = total - target
        unit = f"{int(abs(delta) * cps)}자를" if silent else f"{int(abs(delta) * sps)}음절을"
        if abs(delta) <= target * 0.1:
            notes.append(f"길이가 목표에 맞다 ({total:.1f}초 / 목표 {target:g}초).")
        elif delta > 0:
            notes.append(f"목표보다 {delta:.1f}초 길다. 약 {unit} 줄인다.")
        else:
            notes.append(f"목표보다 {-delta:.1f}초 짧다. 약 {unit} 더하거나 짧게 간다. 짧은 쪽이 대개 낫다.")

    return {
        "mode": "silent" if silent else "spoken",
        "rate": f"초당 {cps:g}자" if silent else f"분당 {spm:g}음절 / {wpm:g}단어",
        "target": target, "total_seconds": round(total, 2),
        "beats": rows, "notes": notes,
    }


def render(a, out=sys.stdout):
    mode = "말없는 릴스" if a["mode"] == "silent" else "말하는 릴스"
    head = (f"비트 시트 · {mode} · 비트 {len(a['beats'])}개 · 약 {a['total_seconds']:.1f}초 · "
            f"{a['rate']}" + (f" · 목표 {a['target']:g}초" if a["target"] else ""))
    print("\n" + head, file=out)
    print("=" * 76, file=out)
    for r in a["beats"]:
        label = kt.pad_to_width(r["label"], 8)
        print(f"  {tc(r['start'])}  {r['dur']:4.1f}초  {label}{r['text']}", file=out)
        for f in r["flags"]:
            print(f"  {'':>6}  {'':>6}  {'':<8}^ {f}", file=out)
    print("-" * 76, file=out)
    for n in a["notes"]:
        print(f"  - {n}", file=out)
    print("", file=out)


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="릴스 대본을 비트 시트로 바꾼다.")
    ap.add_argument("input", nargs="?", default="-", help="대본 파일, 또는 -")
    ap.add_argument("--silent", action="store_true", help="말없는 릴스: 화면 글자 읽는 시간으로 잰다")
    ap.add_argument("--spm", type=float, default=330, help="한국어 말 속도, 분당 음절 (기본 330)")
    ap.add_argument("--wpm", type=float, default=165, help="영어 말 속도, 분당 단어 (기본 165)")
    ap.add_argument("--cps", type=float, default=12, help="말없는 릴스의 한국어 읽기 속도, 초당 글자 (기본 12)")
    ap.add_argument("--target", type=float, help="목표 길이(초)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    a = analyse(kt.read_text(args.input), silent=args.silent, spm=args.spm, wpm=args.wpm,
                cps=args.cps, target=args.target)
    if not a:
        print("대본이 비어 있다", file=sys.stderr)
        sys.exit(2)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)


if __name__ == "__main__":
    main()
