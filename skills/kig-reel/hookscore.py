#!/usr/bin/env python3
"""
hookscore.py - 릴스 첫 줄(훅)을 다섯 가지 기준으로 채점하고, 여러 개를 순위로 비교한다.

한국어와 영어 훅을 모두 채점한다. 한국어는 음절·어절로 길이를 재고, 한국어 숫자
표현(세 가지, 두 배, 1,800만 원), 한국어 인사말·서론, 존댓말 요청형('~하세요')을
알아본다. 영어 훅은 원본(instagram-agent-skill)의 규칙을 그대로 쓴다.

이것이 하는 일:  글만 보고 내 컴퓨터에서 계산하는 다섯 가지 어림 규칙이다.
  길이      말하는 데 4초를 넘지 않는가
  구체성    숫자, 이름, 따옴표로 집은 말처럼 확인할 수 있는 것이 있는가
  긴장감    손해, 금지, 비밀처럼 걸린 것이 있는가
  앞배치    핵심 말이 앞에 있는가, 인사와 서론으로 시작하지 않는가
  말 걸기   보는 사람에게 말하는가

이것이 못 하는 일:  조회수 예측. 원본 저자가 영어 숏폼 훅 74개로 시험했을 때,
일부러 못 쓴 훅을 골라내는 것은 잘했지만(AUC 0.83), 같은 크리에이터의 잘된 훅과
안 된 훅을 가려내는 것은 거의 못 했다(AUC 0.56, 0.50이 동전 던지기). 한국어
규칙은 아직 실제 한국어 숏폼 데이터로 검증하지 않았다. 약한 훅을 촬영 전에 거르는
데만 쓰고, 어느 쪽이 잘될지는 내 계정의 인사이트(3초 유지율)를 믿는다.

각 기준은 0~100점이고 높을수록 좋다.

사용법
  python3 hookscore.py hooks.txt              # 한 줄에 훅 하나, 순위표
  python3 hookscore.py --hook "계약서 한 줄 때문에 1,800만 원을 날렸습니다"
  python3 hookscore.py hooks.txt --json
  pbpaste | python3 hookscore.py -
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kig_text as kt  # noqa: E402

CHECKS = ["LENGTH", "SPECIFICITY", "STAKES", "FRONTLOAD", "ADDRESS"]
LABELS = {"LENGTH": "길이", "SPECIFICITY": "구체성", "STAKES": "긴장감",
          "FRONTLOAD": "앞배치", "ADDRESS": "말 걸기"}
VERDICT_KO = {"STRONG": "강함", "OK": "보통", "WEAK": "약함"}


def clamp(n):
    return max(0.0, min(100.0, n))


# ---------------------------------------------------------------------------
# 영어: 원본 규칙 그대로 (instagram-agent-skill, MIT, Jake Schincariol)
# ---------------------------------------------------------------------------

WORD_RE = re.compile(r"[A-Za-z0-9$%'’-]+")
NUMBER_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?"
    r"(?:%|k\b|x\b|hrs?\b|hours?\b|mins?\b|minutes?\b"
    r"|days?\b|weeks?\b|months?\b|years?\b)?",
    re.IGNORECASE)
PROPER_RE = re.compile(r"(?<!^)\b[A-Z][a-z]{2,}\b")
HASHTAG_RE = re.compile(r"(?:^|\s)#\w+")
EMOJI_RE = kt.EMOJI_RE

SPOKEN_NUMBERS = {
    "zero", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "fifteen", "twenty", "thirty", "forty", "fifty",
    "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
    "billion", "dozen", "half", "twice", "triple",
}
MONEY_WORDS = {
    "dollars", "dollar", "bucks", "grand", "percent", "cents",
    "millionaire", "billionaire", "revenue", "profit", "salary", "rent",
}
STAKES = {
    "stop", "never", "wrong", "mistake", "mistakes", "lost", "lose", "losing",
    "cost", "costs", "broke", "broken", "failed", "failure", "fail", "nobody",
    "no", "not", "don't", "dont", "doesn't", "didn't", "can't", "won't",
    "quit", "quitting", "fired", "deleted", "delete", "killed", "kills", "kill",
    "replaced", "replaces", "cut", "beat", "free", "paid", "charged", "hired",
    "saved", "first",
    "banned", "illegal", "worst", "hate", "hated", "wasted", "waste", "scam",
    "lie", "lied", "lying", "truth", "secret", "hidden", "stole", "stolen",
    "before", "until", "instead", "but", "except", "unless", "problem",
    "risk", "danger", "warning", "regret", "wish", "should", "shouldn't",
    "still", "already", "only", "without", "versus", "vs", "actually",
}
WEAK_OPENERS = [
    "so", "ok", "okay", "hey", "hi", "hello", "guys", "yo", "alright",
    "welcome", "today", "basically", "honestly", "look", "listen", "um",
    "just", "let", "lets", "let's", "i wanted", "i want", "one of",
    "have you", "did you", "do you", "are you", "in this", "in today",
    "the thing", "a lot", "there is", "there are", "this is", "it is",
    "as a", "when it", "if you've", "you know",
]
IMPERATIVES = {
    "stop", "steal", "copy", "delete", "try", "watch", "read", "save",
    "use", "build", "make", "write", "send", "take", "start", "quit",
    "never", "always", "don't", "dont", "do", "put", "run", "check",
}
DEALBREAKERS_EN = [
    (re.compile(r"(?i)^\s*(?:stop scrolling|don'?t scroll)"),
     "'stop scrolling'으로 시작한다. 주목해 달라는 말은 아직 주목받지 못했다는 뜻이다."),
    (re.compile(r"(?i)\b(?:in (?:this|today'?s) (?:video|reel)|i'?m going to show you|i'?ll show you how)\b"),
     "영상 서론이다. 지우고 결과부터 시작한다."),
    (re.compile(r"(?i)^\s*(?:hey |hi |what'?s up |welcome )"),
     "인사로 시작한다. 피드에 인사받으러 온 사람은 없다."),
]


def words_en(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def length_en(text):
    w = words_en(text)
    n = len(w)
    secs = n / 2.75
    chars = len(text.strip())
    if 5 <= n <= 12:
        score = 100.0
    elif n < 5:
        score = clamp(100 - (5 - n) * 20)
    else:
        score = clamp(100 - (n - 12) * 11)
    if chars > 60:
        score -= 12
    return clamp(score), f"단어 {n}개, {chars}자, 말하면 약 {secs:.1f}초 (권장 5~12단어)"


def specificity_en(text):
    nums = [n.strip() for n in NUMBER_RE.findall(text) if n.strip()]
    propers = set(PROPER_RE.findall(text))
    low = [w.lower().strip("'’") for w in words_en(text)]
    spoken = [w for w in low if w in SPOKEN_NUMBERS or w in MONEY_WORDS]
    hits = len(nums) + len(propers) + len(spoken)
    score = 15.0 if hits == 0 else clamp(45 + hits * 30)
    found = ", ".join(nums[:2] + sorted(propers)[:2] + spoken[:2])
    return score, (f"확인할 수 있는 것 {hits}개" + (f": {found}" if found else
                   " (숫자도 이름도 없다)"))


def stakes_en(text):
    w = [x.lower().strip("'’") for x in words_en(text)]
    markers = sorted(set(x for x in w if x in STAKES))
    if re.search(r"\$\s?\d", text):
        markers.append("a price")
    n = len(markers)
    score = {0: 20.0, 1: 70.0}.get(n, 100.0)
    return clamp(score), f"걸린 것 {n}개" + (f": {', '.join(markers[:4])}" if markers else
                                            " (이 문장에는 걸린 것이 없다)")


def frontload_en(text):
    w = words_en(text)
    if not w:
        return 0.0, "비어 있다"
    low = [x.lower().strip("'’") for x in w]
    opener = " ".join(low[:2])
    penalty, hit_opener = 0, None
    for weak in WEAK_OPENERS:
        if opener.startswith(weak) or low[0] == weak:
            penalty, hit_opener = 30, weak
            break
    payload = None
    for i, token in enumerate(low):
        if (token in STAKES or token in SPOKEN_NUMBERS or token in MONEY_WORDS
                or NUMBER_RE.match(w[i]) or (i and PROPER_RE.match(w[i]))):
            payload = i
            break
    if payload is None:
        base, where = 30.0, "핵심 말이 없다"
    elif payload <= 3:
        base, where = 100.0, f"핵심 말이 {payload + 1}번째 단어"
    elif payload <= 6:
        base, where = 70.0, f"핵심 말이 {payload + 1}번째 단어, 더 앞으로"
    else:
        base, where = 40.0, f"핵심 말이 {payload + 1}번째 단어, 너무 늦다"
    return clamp(base - penalty), where + (f"; 약한 시작 \"{hit_opener}\"" if hit_opener else "")


def address_en(text):
    low = text.lower()
    w = [x.lower().strip("'’") for x in words_en(text)]
    if re.search(r"\b(you|your|you're|youre|yourself)\b", low):
        return 100.0, "보는 사람에게 말한다"
    if w and w[0] in IMPERATIVES:
        return 90.0, f"명령형으로 시작 (\"{w[0]}\")"
    if re.search(r"\b(i|my|me|we|our)\b", low):
        return 70.0, "1인칭, 보는 사람은 없다"
    return 35.0, "3인칭, 아무에게도 말하지 않는다"


# ---------------------------------------------------------------------------
# 한국어
# ---------------------------------------------------------------------------

KO_STAKES_RE = re.compile(
    r"(손해|실수|망했|망한|망하고|날렸|날린|날아갔|잃었|잃은|후회|놓치|놓친|위험|경고|절대|"
    r"실패|낭비|아까|비싸|무료|공짜|비밀|아무도|대부분|착각|오해|틀렸|틀린|잘못|그만|"
    r"하지\s*마|마세요|말고|대신|아직도|없이|모르면|몰랐|몰라서|사실은|오히려|차이|"
    r"이득|공개|마감|한정|처음|최고|최악|가장|제일|금지|불법|사기|거짓|숨은|반전|"
    r"vs|VS|→|"
    # 전후 변화도 걸린 것이다: '다섯 시간 걸리던 일이 이제 20분'
    r"걸리던|걸렸던|이제는|만에|줄였|줄인|단축|바뀌었|달라졌)")
KO_PRICE_RE = re.compile(r"\d[\d,.]*\s*(?:만\s*)?(?:천\s*)?원|\d[\d,.]*\s*억")
KO_WEAK_OPENERS = ["안녕하세요", "안녕", "여러분", "오늘은", "오늘", "이번 영상", "이번에는",
                   "이번 시간", "자,", "자 ", "음", "어,", "일단", "먼저", "제가 오늘", "저는 오늘"]
KO_YOU_RE = re.compile(
    r"(여러분|당신|너희|너는|너도|네가|님들|님은|님이|사장님|분들|분이라면|분은|"
    r"[가-힣](?:세요|십시오)(?![가-힣])|"
    r"(?:나요|죠|까요|래요|가요|ㄴ가요)\s*\?|해\s*봐|하지\s*마)")
KO_ME_RE = re.compile(r"(^|\s)(저는|제가|저도|저희|제\s|나는|내가|나도|우리)")
# 한국어는 주어를 자주 뺀다. 지난 일을 말하는 문장('날렸습니다', '바꿨어요')은 대개 1인칭 경험담이다.
KO_PAST_RE = re.compile(r"(?:았|었|였|했|됐|갔|왔|봤|줬|렸|꿨|뒀|쳤|겼|켰|섰|썼)(?:습니다|어요|다|죠|더라고요|거든요)")

DEALBREAKERS_KO = [
    (re.compile(r"^\s*(?:안녕하세요|안녕\s*(?:여러분|하세요)|여러분\s*안녕|반갑습니다|하이\s|헬로)"),
     "인사로 시작한다. 피드에 인사받으러 온 사람은 없다."),
    (re.compile(r"(?:오늘은|오늘\s*영상|이번\s*영상|이번\s*시간|이번\s*포스팅)\S*\s*.{0,25}"
                r"(?:알아보|소개해\s*드리|소개해드리|알려\s*드리려|알려드리려|준비했|이야기해\s*보)"),
     "영상 서론이다. 지우고 결과부터 시작한다."),
    (re.compile(r"^\s*(?:스크롤\s*(?:멈|내리지|그만)|잠깐만?요?\s*[!.,]|잠깐[!,]?\s*(?:스크롤|멈))"),
     "'스크롤 멈춰'로 시작한다. 주목해 달라는 말은 아직 주목받지 못했다는 뜻이다."),
    (re.compile(r"^\s*(?:팔로우|구독|좋아요)\s*(?:하고|먼저|부터|누르고)"),
     "팔로우부터 요구한다. 아직 아무것도 주지 않았다."),
]
SHARED_DEALBREAKERS = [
    (HASHTAG_RE, "훅에 해시태그가 있다. 해시태그는 캡션 맨 아래에 둔다."),
    (EMOJI_RE, "훅에 이모지가 있다. 훅 크기의 화면 문구에는 글자와 이모지 중 하나만 들어간다."),
]


def length_ko(text, sps=5.5):
    secs = kt.spoken_seconds(text, sps=sps)
    syl = kt.hangul_count(text)
    eo = len(kt.eojeol(text))
    chars = len(re.sub(r"\s", "", text))
    if 1.2 <= secs <= 4.0:
        score = 100.0
    elif secs < 1.2:
        score = clamp(100 - (1.2 - secs) * 60)
    else:
        score = clamp(100 - (secs - 4.0) * 25)
    if chars > 30:  # 큰 화면 문구로 두 줄을 넘는다
        score -= 12
    return clamp(score), f"{syl}음절, 어절 {eo}개, 말하면 약 {secs:.1f}초 (권장 1.2~4초)"


def specificity_ko(text):
    found = kt.concrete_markers(text)
    hits = len(found)
    score = 15.0 if hits == 0 else clamp(45 + hits * 30)
    return score, (f"확인할 수 있는 것 {hits}개" + (f": {', '.join(found[:4])}" if found else
                   " (숫자도 이름도 없다)"))


def stakes_ko(text):
    markers = sorted(set(m.group(1) for m in KO_STAKES_RE.finditer(text)))
    if KO_PRICE_RE.search(text):
        markers.append("가격")
    n = len(markers)
    score = {0: 20.0, 1: 70.0}.get(n, 100.0)
    return clamp(score), f"걸린 것 {n}개" + (f": {', '.join(markers[:4])}" if markers else
                                            " (이 문장에는 걸린 것이 없다)")


def first_marker_pos(text):
    """걸린 것이나 확인할 수 있는 것이 처음 나오는 글자 위치."""
    starts = [m.start() for m in KO_STAKES_RE.finditer(text)]
    starts += [m.start() for m in KO_PRICE_RE.finditer(text)]
    for rx in (kt.UNIT_NUMBER_RE, kt.KO_NUMBER_RE, kt.NAME_TOKEN_RE, kt.QUOTED_RE):
        for m in rx.finditer(text):
            if m.group(0).strip() and m.group(0) not in kt.GENERIC_ACRONYMS:
                starts.append(m.start())
                break
    return min(starts) if starts else None


def frontload_ko(text):
    head = text.strip()
    toks = kt.eojeol(head)
    if not toks:
        return 0.0, "비어 있다"
    penalty, hit_opener = 0, None
    for weak in KO_WEAK_OPENERS:
        if head.startswith(weak):
            penalty, hit_opener = 30, weak.strip(" ,")
            break
    pos = first_marker_pos(head)
    payload = None if pos is None else len(head[:pos].split())
    if payload is None:
        base, where = 30.0, "핵심 말이 없다"
    elif payload <= 1:
        base, where = 100.0, f"핵심 말이 {payload + 1}번째 어절"
    elif payload <= 3:
        base, where = 70.0, f"핵심 말이 {payload + 1}번째 어절, 더 앞으로"
    else:
        base, where = 40.0, f"핵심 말이 {payload + 1}번째 어절, 너무 늦다"
    return clamp(base - penalty), where + (f"; 약한 시작 \"{hit_opener}\"" if hit_opener else "")


def address_ko(text):
    if KO_YOU_RE.search(text):
        return 100.0, "보는 사람에게 말한다"
    if KO_ME_RE.search(text):
        return 70.0, "1인칭, 보는 사람은 없다"
    if KO_PAST_RE.search(text):
        return 70.0, "1인칭 경험담(주어 생략), 보는 사람은 없다"
    return 35.0, "3인칭, 아무에게도 말하지 않는다"


# ---------------------------------------------------------------------------

def run(text, sps=5.5):
    """(results, overall, verdict, flags). results[check] = (score, detail)."""
    lang = kt.lang_of(text)
    if lang == "ko":
        results = {
            "LENGTH": length_ko(text, sps),
            "SPECIFICITY": specificity_ko(text),
            "STAKES": stakes_ko(text),
            "FRONTLOAD": frontload_ko(text),
            "ADDRESS": address_ko(text),
        }
        rules = DEALBREAKERS_KO + SHARED_DEALBREAKERS
    else:
        results = {
            "LENGTH": length_en(text),
            "SPECIFICITY": specificity_en(text),
            "STAKES": stakes_en(text),
            "FRONTLOAD": frontload_en(text),
            "ADDRESS": address_en(text),
        }
        rules = DEALBREAKERS_EN + SHARED_DEALBREAKERS
    flags = [msg for pattern, msg in rules if pattern.search(text)]
    scores = [results[c][0] for c in CHECKS]
    # 가장 약한 기준이 훅 전체를 붙잡는다. 엄지는 약점 하나면 지나간다.
    overall = clamp(statistics.mean(scores) * 0.6 + min(scores) * 0.4 - len(flags) * 15)
    verdict = "STRONG" if overall >= 70 and min(scores) >= 55 and not flags else (
        "OK" if overall >= 50 else "WEAK")
    return results, overall, verdict, flags


def bar(score, width=24):
    filled = round(score / 100 * width)
    return "#" * filled + "." * (width - filled)


def render_one(text, results, overall, verdict, flags, out=sys.stdout):
    print("\n훅 점수", file=out)
    print("=" * 62, file=out)
    print(f"  \"{text.strip()}\"\n", file=out)
    for name in CHECKS:
        score, detail = results[name]
        print(f"  {kt.pad_to_width(LABELS[name], 9)} {bar(score)} {score:5.1f}", file=out)
        print(f"  {'':<9} {detail}", file=out)
    print("-" * 62, file=out)
    print(f"  {kt.pad_to_width('훅 점수', 9)} {bar(overall)} {overall:5.1f}   {VERDICT_KO[verdict]}", file=out)
    for f in flags:
        print(f"\n  탈락 사유  {f}", file=out)
    if verdict != "STRONG":
        weakest = min(CHECKS, key=lambda c: results[c][0])
        print(f"\n  가장 약한 기준: {LABELS[weakest]}. 그것부터 고치고 다시 돌린다.", file=out)
    print("", file=out)


def render_table(rows, out=sys.stdout):
    print("\n훅 순위\n" + "=" * 78, file=out)
    for i, r in enumerate(rows, 1):
        mark = "->" if i == 1 else "  "
        hook = r["hook"] if kt.display_width(r["hook"]) <= 60 else kt.cut_by_width(r["hook"], 57) + "..."
        print(f"{mark} {r['score']:5.1f} {VERDICT_KO[r['verdict']]:<3} {hook}", file=out)
        w = r["weakest"]
        print(f"        가장 약한 기준: {LABELS[w]} ({r['checks'][w]['score']:.0f})", file=out)
        for f in r["flags"]:
            print(f"        탈락 사유: {f}", file=out)
    print("\n1등으로 찍는다. 1등이 50점 아래면 아직 훅이 없는 것이다.\n", file=out)


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="릴스 훅을 다섯 가지 기준으로 채점한다.")
    ap.add_argument("input", nargs="?", default="-", help="한 줄에 훅 하나인 파일, 또는 -")
    ap.add_argument("--hook", help="훅 하나를 바로 채점")
    ap.add_argument("--spm", type=float, default=330, help="한국어 말 속도, 분당 음절 (기본 330)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.hook:
        lines = [args.hook]
    else:
        lines = [l.strip() for l in kt.read_text(args.input).splitlines() if l.strip()]
    if not lines:
        print("채점할 훅이 없다", file=sys.stderr)
        sys.exit(2)

    sps = args.spm / 60.0
    payload = []
    for line in lines:
        results, overall, verdict, flags = run(line, sps=sps)
        payload.append({
            "hook": line,
            "lang": kt.lang_of(line),
            "checks": {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()},
            "weakest": min(CHECKS, key=lambda c: results[c][0]),
            "flags": flags,
            "score": round(overall, 1),
            "verdict": verdict,
        })

    if args.json:
        print(json.dumps(payload if len(payload) > 1 else payload[0], indent=2, ensure_ascii=False))
        return
    if len(payload) == 1:
        results, overall, verdict, flags = run(lines[0], sps=sps)
        render_one(lines[0], results, overall, verdict, flags)
    else:
        render_table(sorted(payload, key=lambda r: -r["score"]))
    sys.exit(0 if max(p["score"] for p in payload) >= 70 else 1)


if __name__ == "__main__":
    main()
