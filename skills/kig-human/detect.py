#!/usr/bin/env python3
"""
detect.py - 글이 얼마나 기계가 쓴 것처럼 보이는지 다섯 가지로 채점한다. 한국어와 영어 모두.

이것이 하는 일:  공개된 AI 판별기들이 보는 신호를 본뜬 다섯 가지 어림 규칙이다.
문장 길이의 들쭉날쭉함, 구체성, 상투어 밀도, 문장부호 흔적, 말투. 모두 내 컴퓨터에서
글만 보고 계산한다. 아무것도 보내지 않는다.

이것이 아닌 것:  GPTZero, Copyleaks, KatchGPT 같은 판별 서비스. 그 서비스를 부르지 않고
그 판정을 약속하지 못한다. 그들이 공통으로 보는 것을 짚을 뿐이다. 한국어 규칙은 실제
한국어 판별 데이터로 검증하지 않았다.

한국어 글에서 달라지는 것:
  - 둥근 따옴표(‘’ “”)와 말줄임표(…)를 기계 흔적으로 세지 않는다. 맞춤법에 맞는 부호다.
  - 영어의 축약형(don't) 대신, 한국어는 같은 종결어미가 줄지어 나오는지 본다.
  - 상투어는 slop.json의 한국어 사전(상투어, 번역투, 서론·맺음말, 과장어, 참여 유도)으로 센다.
    과장어는 사람도 쓰는 말이라 절반만 센다.

각 기준은 '사람다움' 0~100점이고 높을수록 좋다.

사용법
  python3 detect.py draft.txt
  python3 detect.py draft.txt clean.txt     # 고치기 전후 비교
  pbpaste | python3 detect.py -
  python3 detect.py draft.txt --json
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import statistics
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kig_text as kt  # noqa: E402

LEX = os.path.join(HERE, "slop.json")
CHECKS = ["BURSTINESS", "SPECIFICITY", "SLOP DENSITY", "FINGERPRINT", "VOICE"]
LABELS = {"BURSTINESS": "들쭉날쭉함", "SPECIFICITY": "구체성", "SLOP DENSITY": "상투어",
          "FINGERPRINT": "부호 흔적", "VOICE": "말투"}
VERDICT_KO = {"PASS": "통과", "REVIEW": "검토", "FLAGGED": "의심"}

# 영어 규칙 (원본 그대로)
SENT_RE = re.compile(r"[^.!?\n]+[.!?]*")
WORD_RE = re.compile(r"[A-Za-z']+")
CONTRACTIONS = re.compile(r"\b\w+'(?:s|t|re|ve|ll|d|m)\b", re.IGNORECASE)
PRONOUNS = re.compile(r"\b(i|me|my|mine|we|us|our|you|your)\b", re.IGNORECASE)
NUMBERS = re.compile(r"\b\d[\d,.]*%?\b|\$\d")
PROPER = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)

# 한국어
KO_PERSON = re.compile(r"(?<![가-힣])(저는|제가|저도|저희|제\s|나는|내가|나도|우리|여러분|당신|님)")
KO_ENDING = re.compile(r"(습니다|니다|어요|아요|해요|에요|예요|죠|네요|군요|거든요|더라고요|잖아요|다|요)[.!?…~]*\s*$")


def clamp(n):
    return max(0.0, min(100.0, n))


def scale(value, human, machine):
    if human == machine:
        return 50.0
    return clamp((value - machine) / (human - machine) * 100)


# ---------------------------------------------------------------- 영어

def sentences_en(text):
    return [s.strip() for s in SENT_RE.findall(text) if len(s.split()) > 2]


def burstiness_en(text):
    lens = [len(s.split()) for s in sentences_en(text)]
    if len(lens) < 4:
        return 50.0, "판단하기에 짧다"
    mean = statistics.mean(lens)
    cv = statistics.pstdev(lens) / mean if mean else 0
    return scale(cv, human=0.70, machine=0.22), f"문장 {len(lens)}개의 길이 변동 {cv:.2f} (0.55 이상이 좋다)"


def specificity_en(text):
    w = WORD_RE.findall(text)
    if len(w) < 25:
        return 50.0, "판단하기에 짧다"
    hits = len(NUMBERS.findall(text)) + len(set(PROPER.findall(text)))
    density = hits * 100 / len(w)
    return scale(density, human=6.0, machine=0.5), f"확인할 것 {hits}개, 100단어당 {density:.1f}개 (4 이상이 좋다)"


def slop_en(text, lex):
    w = WORD_RE.findall(text)
    if not w:
        return 50.0, "비어 있다"
    hits, found = 0, []
    for entry in lex["words"] + lex["phrases"]:
        pattern = re.compile(r"\b" + re.escape(entry["find"]).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE)
        n = len(pattern.findall(text))
        if n:
            hits += n
            found.append(entry["find"])
    density = hits * 100 / len(w)
    detail = f"상투어 {hits}개, 100단어당 {density:.1f}개"
    if found:
        detail += " (" + ", ".join(sorted(found)[:4]) + (", ..." if len(found) > 4 else "") + ")"
    return scale(density, human=0.0, machine=4.0), detail


def voice_en(text, lex):
    w = WORD_RE.findall(text)
    if len(w) < 25:
        return 50.0, "판단하기에 짧다"
    per100 = 100 / len(w)
    contractions = len(CONTRACTIONS.findall(text)) * per100
    person = len(PRONOUNS.findall(text)) * per100
    tells, names = structure_tells(text, lex, "en")
    bullets = [len(b.split()) for b in re.findall(r"(?m)^\s*[-*•]\s+(.+)$", text)]
    uniform = len(bullets) >= 3 and statistics.pstdev(bullets) < 1.6
    score = (scale(contractions, human=3.0, machine=0.0) * 0.35
             + scale(person, human=8.0, machine=1.0) * 0.35
             + clamp(100 - tells * 22) * 0.30)
    if uniform:
        score -= 12
        names.append("uniform-bullets")
    detail = f"축약형 {contractions:.1f}, 인칭 {person:.1f} (100단어당), 구조 흔적 {tells}개"
    if names:
        detail += " [" + ", ".join(names[:4]) + "]"
    return clamp(score), detail


# ---------------------------------------------------------------- 한국어

def ko_sentences(text):
    return [s for s in kt.sentences(text) if len(kt.eojeol(s)) >= 3]


def burstiness_ko(text):
    lens = [len(re.sub(r"\s", "", s)) for s in ko_sentences(text)]
    if len(lens) < 4:
        return 50.0, "판단하기에 짧다"
    mean = statistics.mean(lens)
    cv = statistics.pstdev(lens) / mean if mean else 0
    return scale(cv, human=0.65, machine=0.20), f"문장 {len(lens)}개의 길이 변동 {cv:.2f} (0.5 이상이 좋다)"


def specificity_ko(text):
    eo = kt.eojeol(text)
    if len(eo) < 20:
        return 50.0, "판단하기에 짧다"
    hits = len(kt.concrete_markers(text))
    density = hits * 100 / len(eo)
    return scale(density, human=6.0, machine=0.5), f"확인할 것 {hits}개, 100어절당 {density:.1f}개 (4 이상이 좋다)"


def slop_ko(text, lex):
    eo = kt.eojeol(text)
    if not eo:
        return 50.0, "비어 있다"
    ko = lex.get("ko", {})
    hits, found = 0.0, []
    for f in ko.get("flag", []):
        n = len(re.findall(f["find_re"], text))
        if n:
            hits += n * (0.5 if f["family"] == "과장어" else 1.0)
            found.append(f["name"])
    for r in ko.get("replace", []):
        n = text.count(r["find"])
        if n:
            hits += n
            found.append(r["find"])
    for r in ko.get("replace_re", []):
        n = len(re.findall(r["find_re"], text))
        if n:
            hits += n
            found.append(r["name"])
    for entry in lex["words"] + lex["phrases"]:  # 한국어 글에 섞인 영어 상투어
        n = len(re.findall(r"\b" + re.escape(entry["find"]).replace(r"\ ", r"\s+") + r"\b", text, re.IGNORECASE))
        if n:
            hits += n
            found.append(entry["find"])
    density = hits * 100 / len(eo)
    detail = f"상투어 {hits:g}개, 100어절당 {density:.1f}개"
    if found:
        detail += " (" + ", ".join(found[:4]) + (", ..." if len(found) > 4 else "") + ")"
    return scale(density, human=0.0, machine=4.0), detail


def ending_share(text):
    ends = []
    for s in ko_sentences(text):
        m = KO_ENDING.search(s)
        if m:
            ends.append(m.group(1))
    if len(ends) < 5:
        return None, 0.0, len(ends)
    word, n = collections.Counter(ends).most_common(1)[0]
    return word, n / len(ends), len(ends)


def voice_ko(text, lex):
    eo = kt.eojeol(text)
    if len(eo) < 20:
        return 50.0, "판단하기에 짧다"
    tells, names = structure_tells(text, lex, "ko")
    word, share, n_end = ending_share(text)
    mono = 100.0 if word is None else scale(share, human=0.6, machine=1.0)
    person = len(KO_PERSON.findall(text)) * 100 / len(eo)
    score = clamp(100 - tells * 22) * 0.5 + mono * 0.25 + scale(person, human=5.0, machine=0.3) * 0.25
    detail = f"구조 흔적 {tells}개"
    if word:
        detail += f", 종결어미 '{word}' {share:.0%}"
    detail += f", 인칭 {person:.1f} (100어절당)"
    if names:
        detail += " [" + ", ".join(names[:3]) + "]"
    return clamp(score), detail


# ---------------------------------------------------------------- 공통

def structure_tells(text, lex, lang):
    groups = [lex["structures"]] + ([lex.get("ko", {}).get("structures", [])] if lang == "ko" else [])
    tells, names = 0, []
    for group in groups:
        for s in group:
            try:
                n = len(re.compile(s["regex"], re.MULTILINE).findall(text))
            except re.error:
                continue
            if n:
                tells += n
                names.append(s["id"])
    return tells, names


def fingerprint(text, lang):
    invisible = len(kt.invisible_chars(text))
    em = text.count("—")
    nbsp = sum(text.count(c) for c in "\u00A0\u202F\u2007")
    if lang == "ko":
        total = invisible * 4 + em * 2 + nbsp
        detail = f"보이지 않는 문자 {invisible}, em dash {em}, 고정 공백 {nbsp} (한국어 따옴표·말줄임표는 세지 않는다)"
    else:
        curly = sum(text.count(c) for c in "‘’“”")
        ellip = text.count("…")
        total = invisible * 4 + em * 2 + curly + ellip + nbsp
        detail = (f"보이지 않는 문자 {invisible}, em dash {em}, 둥근 따옴표 {curly}, "
                  f"말줄임표 {ellip}, 고정 공백 {nbsp}")
    per1k = total * 1000 / max(len(text), 1)
    return scale(per1k, human=0.0, machine=12.0), detail


def run(text, lex):
    lang = kt.lang_of(text)
    if lang == "ko":
        results = {
            "BURSTINESS": burstiness_ko(text),
            "SPECIFICITY": specificity_ko(text),
            "SLOP DENSITY": slop_ko(text, lex),
            "FINGERPRINT": fingerprint(text, "ko"),
            "VOICE": voice_ko(text, lex),
        }
    else:
        results = {
            "BURSTINESS": burstiness_en(text),
            "SPECIFICITY": specificity_en(text),
            "SLOP DENSITY": slop_en(text, lex),
            "FINGERPRINT": fingerprint(text, "en"),
            "VOICE": voice_en(text, lex),
        }
    scores = [results[c][0] for c in CHECKS]
    overall = statistics.mean(scores) * 0.6 + min(scores) * 0.4
    verdict = "PASS" if overall >= 70 and min(scores) >= 55 else ("REVIEW" if overall >= 50 else "FLAGGED")
    return results, overall, verdict, lang


def bar(score, width=24):
    filled = round(score / 100 * width)
    return "#" * filled + "." * (width - filled)


def render(results, overall, verdict, label=None, out=sys.stdout):
    title = "AI 말투 점검" + (f"  -  {label}" if label else "")
    print("\n" + title, file=out)
    print("=" * 62, file=out)
    for name in CHECKS:
        score, detail = results[name]
        print(f"  {kt.pad_to_width(LABELS[name], 11)} {bar(score)} {score:5.1f}", file=out)
        print(f"  {'':<11} {detail}", file=out)
    print("-" * 62, file=out)
    print(f"  {kt.pad_to_width('사람다움', 11)} {bar(overall)} {overall:5.1f}   {VERDICT_KO[verdict]}", file=out)
    if verdict != "PASS":
        weakest = min(CHECKS, key=lambda c: results[c][0])
        print(f"\n  가장 약한 신호: {LABELS[weakest]}. 그것부터 고친다.", file=out)
    print("", file=out)


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="글이 얼마나 기계가 쓴 것처럼 보이는지 채점한다.")
    ap.add_argument("input", nargs="?", default="-", help="파일, 또는 -")
    ap.add_argument("compare", nargs="?", help="두 번째 파일 (전후 비교)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lexicon", default=LEX)
    args = ap.parse_args()

    with open(args.lexicon, encoding="utf-8") as fh:
        lex = json.load(fh)
    targets = [(args.input, kt.read_text(args.input))]
    if args.compare:
        targets.append((args.compare, kt.read_text(args.compare)))

    payload = []
    for name, text in targets:
        results, overall, verdict, lang = run(text, lex)
        payload.append({
            "source": name, "lang": lang,
            "checks": {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()},
            "human_score": round(overall, 1), "verdict": verdict,
        })
    if args.json:
        print(json.dumps(payload if args.compare else payload[0], indent=2, ensure_ascii=False))
        return
    for (name, text), p in zip(targets, payload):
        results, overall, verdict, _ = run(text, lex)
        render(results, overall, verdict, label=os.path.basename(name) if args.compare else None)
    if args.compare:
        a, b = payload
        print(f"  {a['human_score']:.1f} {VERDICT_KO[a['verdict']]}  ->  "
              f"{b['human_score']:.1f} {VERDICT_KO[b['verdict']]}   ({b['human_score'] - a['human_score']:+.1f})\n")
    sys.exit(0 if payload[-1]["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
