#!/usr/bin/env python3
"""
humanize.py - 초안에서 기계가 남긴 흔적을 걷어 낸다. 한국어와 영어 모두.

순서대로 네 단계를 거친다.

  1. 보이지 않는 문자  사람 키보드가 만들지 않는 문자를 지운다. 폭 0 공백, 단어 결합자,
                      소프트 하이픈, BOM, 유니코드 태그 문자. 빈 줄을 만들려고 혼자 놓은
                      '\u3164'(한글 채움 문자)와 '\u2800'(점자 빈칸)는 사람이 일부러 넣은 것이라 남긴다.
  2. 문장부호         em dash(—)는 쉼표로 바꾼다. 영어 글에서는 둥근 따옴표를 곧은
                      따옴표로 바꾸지만, 한국어 글에서는 ‘’ “” … ·를 그대로 둔다.
                      한국어 맞춤법에 맞는 문장부호이기 때문이다.
  3. 낱말             영어: slop.json의 상투어를 쉬운 말로 바꾼다(원본 규칙).
                      한국어: 뜻이 바뀌지 않는 것만 자동으로 고친다. 이중 피동
                      ('되어진다' → '된다', '보여지는' → '보이는')과 '~하도록 하겠습니다'.
  4. 표시만 하는 것   문장 모양을 바꿔야 하는 것은 고치지 않고 알려 준다. 고칠지는 사람이
                      판단한다. '단순히 X가 아니라 Y', 질문으로 시작하는 도입, 서론과 정리
                      문단, 번역투, 과장어, 종결어미가 모두 같은 글.

사용법
  python3 humanize.py draft.txt
  python3 humanize.py draft.txt --report
  python3 humanize.py draft.txt -o clean.txt --report
  pbpaste | python3 humanize.py - --report
  python3 humanize.py draft.txt --json
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kig_text as kt  # noqa: E402

LEX = os.path.join(HERE, "slop.json")
URL_RE = re.compile(r"https?://\S+|www\.\S+|\S+@\S+\.\S+")
SENT_RE = re.compile(r"[^.!?\n]+[.!?]*")
ENDING_RE = re.compile(r"(습니다|니다|어요|아요|해요|에요|예요|이에요|죠|네요|군요|다|요)[.!?…]*\s*$")


def load_lexicon(path=LEX):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cp(spec):
    if "-" in spec:
        a, b = spec.split("-")
        return (int(a[2:], 16), int(b[2:], 16))
    return int(spec[2:], 16)


def protect_urls(text):
    found = []

    def stash(m):
        found.append(m.group(0))
        return f"\x00URL{len(found) - 1}\x00"

    return URL_RE.sub(stash, text), found


def restore_urls(text, found):
    for i, url in enumerate(found):
        text = text.replace(f"\x00URL{i}\x00", url)
    return text


def pass_invisible(text, lex):
    hits = []
    for entry in lex["invisible"]:
        cp = _cp(entry["cp"])
        if isinstance(cp, tuple):
            pattern = "[" + re.escape(chr(cp[0])) + "-" + re.escape(chr(cp[1])) + "]"
        else:
            pattern = re.escape(chr(cp))
        n = len(re.findall(pattern, text))
        if n:
            hits.append({"name": entry["cp"] + " " + entry["name"], "count": n, "action": entry["action"]})
            text = re.sub(pattern, "" if entry["action"] == "delete" else " ", text)
    stray = [c for c in text if unicodedata.category(c) == "Cf" and c != "\x00"]
    if stray:
        hits.append({"name": "그 밖의 보이지 않는 서식 문자", "count": len(stray), "action": "delete"})
        text = "".join(c for c in text if unicodedata.category(c) != "Cf" or c == "\x00")
    # 빈 줄용 문자(\u3164, \u2800)는 혼자 놓였을 때만 남긴다.
    lines, removed = [], 0
    for line in text.split("\n"):
        if line.strip() and all(c in kt.FUNCTIONAL_BLANKS or c.isspace() for c in line):
            lines.append(line)
            continue
        n = sum(line.count(c) for c in kt.FUNCTIONAL_BLANKS)
        if n:
            removed += n
            for c in kt.FUNCTIONAL_BLANKS:
                line = line.replace(c, "")
        lines.append(line)
    if removed:
        hits.append({"name": "글 사이에 섞인 빈칸 문자(\u3164, \u2800)", "count": removed, "action": "delete"})
    return "\n".join(lines), hits


def pass_typographic(text, lex, lang):
    hits = []
    keep = set(lex.get("ko", {}).get("keep_in_korean", [])) if lang == "ko" else set()
    for entry in lex["typographic"]:
        ch = entry["from"]
        if ch in keep:
            continue
        n = text.count(ch)
        if not n:
            continue
        hits.append({"name": f"{ch} {entry['name']}", "count": n, "to": entry["to"].strip() or "(공백)"})
        if ch == "—":
            text = re.sub(r"\s*—\s*", ", ", text)
        elif ch == "–":
            text = re.sub(r"\s*–\s*(?=\d)", "-", text)
            text = re.sub(r"\s+–\s+", ", ", text)
            text = text.replace("–", "-")
        else:
            text = text.replace(ch, entry["to"])
    text = re.sub(r",\s*([,.;:!?])", r"\1", text)
    text = re.sub(r",\s*\n", "\n", text)
    return text, hits


def _match_case(src, repl):
    if not repl:
        return repl
    if src.isupper() and len(src) > 1:
        return repl.upper()
    if src[0].isupper():
        return repl[0].upper() + repl[1:]
    return repl


def pass_lexical_en(text, lex):
    """원본 규칙: 영어 상투어를 쉬운 말로. 긴 것부터."""
    hits = []
    entries = sorted(lex["phrases"] + lex["words"], key=lambda e: len(e["find"]), reverse=True)
    for entry in entries:
        find = entry["find"]
        pattern = re.compile(r"\b" + re.escape(find).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE)
        found = pattern.findall(text)
        if not found:
            continue
        hits.append({"find": find, "replace": entry["replace"] or "(삭제)",
                     "count": len(found), "family": entry["family"]})
        text = pattern.sub(lambda m: _match_case(m.group(0), entry["replace"]), text)
    if hits:
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"(?m)^[ \t]*(?:[,.;:]+[ \t]*)+", "", text)
        text = re.sub(r"(?m)^[ \t](?=\S)", "", text)
        text = re.sub(r"\s+([,.;:!?])", r"\1", text)
        text = re.sub(r",\s*([,.;:!?])", r"\1", text)
        text = text.replace("...", "\x00ELL\x00")
        text = re.sub(r"\.\s*\.+", ".", text)
        text = re.sub(r"([!?])\s*\.", r"\1", text)
        text = text.replace("\x00ELL\x00", "...")
        text = re.sub(r"(?m)^[ \t]+$", "", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
    return text, hits


def pass_lexical_ko(text, lex):
    """한국어: 뜻이 바뀌지 않는 것만 고친다."""
    hits = []
    ko = lex.get("ko", {})
    for entry in sorted(ko.get("replace", []), key=lambda e: len(e["find"]), reverse=True):
        n = text.count(entry["find"])
        if n:
            hits.append({"find": entry["find"], "replace": entry["replace"], "count": n, "family": entry["family"]})
            text = text.replace(entry["find"], entry["replace"])
    for entry in ko.get("replace_re", []):
        pattern = re.compile(entry["find_re"])
        found = pattern.findall(text)
        if found:
            hits.append({"find": entry["name"], "replace": "~하겠습니다", "count": len(found), "family": entry["family"]})
            text = pattern.sub(entry["replace"], text)
    return text, hits


def ending_monotony(text):
    """종결어미가 거의 다 같은지. (가장 흔한 어미, 비율, 문장 수)"""
    ends = []
    for s in kt.sentences(text):
        if len(kt.eojeol(s)) < 3:
            continue
        m = ENDING_RE.search(s)
        if m:
            ends.append(m.group(1))
    if len(ends) < 6:
        return None
    word, n = collections.Counter(ends).most_common(1)[0]
    return word, n / len(ends), len(ends)


def scan_structures(text, lex, lang):
    flags = []
    groups = [lex["structures"]]
    if lang == "ko":
        groups.append(lex.get("ko", {}).get("structures", []))
    for group in groups:
        for s in group:
            try:
                pattern = re.compile(s["regex"], re.MULTILINE)
            except re.error:
                continue
            found = pattern.findall(text)
            if found:
                name = s.get("name_ko", s["name"]) if lang == "ko" else s["name"]
                fix = s.get("fix_ko", s["fix"]) if lang == "ko" else s["fix"]
                flags.append({"name": name, "count": len(found), "fix": fix})
    if lang == "ko":
        for f in lex.get("ko", {}).get("flag", []):
            found = re.findall(f["find_re"], text)
            if found:
                flags.append({"name": f"[{f['family']}] {f['name']}", "count": len(found), "fix": f["fix"]})
        n = len(re.findall(r"수\s*있(?:습니다|어요|다|는|을)", text))
        if n >= 3:
            flags.append({"name": f"'~수 있습니다'가 {n}번", "count": n,
                          "fix": "할 수 있으면 '합니다'로 단정한다. 가능성은 꼭 필요한 곳에만."})
        mono = ending_monotony(text)
        if mono and mono[1] >= 0.85:
            flags.append({"name": f"종결어미가 거의 다 '{mono[0]}' ({mono[1]:.0%}, {mono[2]}문장)", "count": mono[2],
                          "fix": "몇 문장은 짧게 끊거나 다른 어미로 맺는다. 같은 어미가 줄지어 있으면 기계처럼 읽힌다."})
        lens = [len(re.sub(r"\s", "", s)) for s in kt.sentences(text) if len(kt.eojeol(s)) >= 3]
    else:
        lens = [len(s.split()) for s in SENT_RE.findall(text) if len(s.split()) > 2]
    if len(lens) >= 4:
        mean = sum(lens) / len(lens)
        var = sum((n - mean) ** 2 for n in lens) / len(lens)
        cv = (var ** 0.5) / mean if mean else 0
        if cv < 0.35:
            flags.append({"name": f"문장 길이가 고르다 (변동 {cv:.2f})", "count": len(lens),
                          "fix": "한 문장은 반으로 자르고, 다른 문장은 길게 둔다. 기계는 고르게 쓴다."})
    return flags


def restore_capitals(original, text):
    starts = re.findall(r"(?:^|[.!?]\s+|\n)\s*([A-Za-z])", original)
    if not starts or sum(1 for c in starts if c.isupper()) * 2 < len(starts):
        return text
    return re.sub(r"(?:^|(?<=[.!?] )|(?<=[.!?]\n)|(?<=\n))\s*([a-z])",
                  lambda m: m.group(0)[:-1] + m.group(1).upper(), text)


def humanize(text, lex):
    lang = kt.lang_of(text)
    raw_for_case = text
    text, urls = protect_urls(text)
    text, inv = pass_invisible(text, lex)
    text, typo = pass_typographic(text, lex, lang)
    text, lexi = pass_lexical_en(text, lex)
    if lang == "ko":
        text, lexi_ko = pass_lexical_ko(text, lex)
        lexi += lexi_ko
    else:
        text = restore_capitals(raw_for_case, text)
    text = restore_urls(text, urls)
    return text.strip() + "\n", {
        "lang": lang,
        "invisible": inv,
        "typographic": typo,
        "lexical": lexi,
        "structures": scan_structures(text, lex, lang),
    }


def render_report(report, out=sys.stderr):
    def head(title):
        print(f"\n{title}\n" + "-" * 40, file=out)

    total = sum(h["count"] for h in report["invisible"]) \
        + sum(h["count"] for h in report["typographic"]) \
        + sum(h["count"] for h in report["lexical"])
    head("다듬기 보고")
    print(f"기계 흔적 {total}개를 고쳤고, 사람이 판단할 것 {len(report['structures'])}가지를 표시했다", file=out)
    if report["invisible"]:
        head("1. 보이지 않는 문자")
        for h in report["invisible"]:
            print(f"  {h['count']:>3}개  {h['name']}  -> {'삭제' if h['action'] == 'delete' else '공백'}", file=out)
    if report["typographic"]:
        head("2. 문장부호")
        for h in report["typographic"]:
            print(f"  {h['count']:>3}개  {h['name']}  -> {h['to']}", file=out)
    if report["lexical"]:
        head("3. 낱말")
        for h in report["lexical"]:
            print(f"  {h['count']:>3}개  {h['find']}  -> {h['replace']}   [{h['family']}]", file=out)
    if report["structures"]:
        head("4. 표시만 한 것 (직접 고친다)")
        for h in report["structures"]:
            print(f"  {h['count']:>3}개  {h['name']}\n         {h['fix']}", file=out)
    if not any(report[k] for k in ("invisible", "typographic", "lexical", "structures")):
        head("깨끗함")
        print("  걷어 낼 것이 없다.", file=out)
    print("", file=out)


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="초안에서 기계가 남긴 흔적을 걷어 낸다.")
    ap.add_argument("input", nargs="?", default="-", help="파일, 또는 -")
    ap.add_argument("-o", "--out", help="고친 글을 이 파일에 쓴다")
    ap.add_argument("--report", action="store_true", help="무엇을 고쳤는지 표준 오류로 보여 준다")
    ap.add_argument("--json", action="store_true", help="{text, report}를 JSON으로")
    ap.add_argument("--lexicon", default=LEX, help="slop.json 경로")
    args = ap.parse_args()

    raw = kt.read_text(args.input)
    lex = load_lexicon(args.lexicon)
    clean, report = humanize(raw, lex)
    if args.json:
        print(json.dumps({"text": clean, "report": report}, indent=2, ensure_ascii=False))
        return
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(clean)
        print(f"{args.out}에 썼다", file=sys.stderr)
    else:
        sys.stdout.write(clean)
    if args.report:
        render_report(report)


if __name__ == "__main__":
    main()
