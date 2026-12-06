#!/usr/bin/env python3
"""
caption.py - 인스타그램 캡션을 점검하고, 피드에서 '더 보기' 앞에 보이는 부분을 그대로 보여 준다.

피드는 캡션의 앞부분만 보여 주고 나머지는 '더 보기' 뒤에 숨긴다. 실패하는 캡션은
대부분 거기서 실패한다. 훅이 세 번째 문장에 있거나, 첫 줄이 인사이거나, 해시태그로
시작한다. 이 도구는 보이는 부분을 상자로 그려 스크롤하던 사람의 눈으로 읽게 하고,
점검할 만한 것들을 점검한다.

보이는 부분은 글자 수가 아니라 화면 폭으로 잰다. 한글은 영문보다 두 배쯤 넓어서
영어 기준 125자는 한글로 60자 안팎이다. 기본값은 폭 125(영문 125자, 한글 약 62자)다.
실제 길이는 기기, 글꼴 크기, 줄바꿈, 계정 이름 길이에 따라 달라진다. 내 휴대폰에서
한 번 보고 --truncate로 맞추고, 계정 이름 폭을 빼려면 --handle을 준다.

한국에서 광고·협찬 게시물은 '광고' 또는 '협찬'을 캡션 첫 부분에 한국어로 밝혀야 한다
(공정거래위원회 추천·보증 심사지침). --ad를 주거나 캡션에 협찬·제공 같은 말이 있으면
표기 위치를 점검한다. 법률 자문은 아니다.

사용법
  python3 caption.py caption.txt
  python3 caption.py caption.txt --keywords "홈카페,핸드드립" --keyword 레시피
  python3 caption.py caption.txt --ad --handle my_cafe
  pbpaste | python3 caption.py -
  python3 caption.py caption.txt --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kig_text as kt  # noqa: E402

LIMIT = 2200            # 인스타그램 캡션 최대 글자 수
TRUNCATE = 125          # '더 보기' 앞에 보이는 폭(영문 기준). 한글은 2로 센다.
HASHTAG_LIMIT = 5       # 2025-12-18부터 게시물당 5개 (원본 저장소가 확인한 날짜)
MENTION_LIMIT = 20

HASHTAG_RE = re.compile(r"(?:^|(?<=\s))(#[^\s#@]+)")
MENTION_RE = re.compile(r"(?:^|(?<=\s))(@[A-Za-z0-9_.]+)")
LINK_RE = re.compile(
    r"https?://\S+|\bwww\.\S+|"
    r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|co|kr|net|org|io|ai|app|me|ly|ee|gl|la|shop|store|"
    r"link|site|xyz|page|blog|tv)(?:/\S*)?\b", re.IGNORECASE)
CONCRETE_EN = re.compile(r"\$\s?\d|\b\d[\d,.]*\b|(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)

KEYWORD_ASK_RE = re.compile(
    r"댓글(?:에|로|창에)?\s*[‘'\"“「『]?([^\s‘’'\"“”「」『』]{1,20}?)[’'\"”」』]?\s*"
    r"(?:이라고|라고|을|를)?\s*(?:남겨|달아|적어|써|입력)")
ASKS = [
    (KEYWORD_ASK_RE, "댓글 키워드"),
    (re.compile(r"저장(?:해\s*(?:두세요|주세요|놓으세요|두고)|하세요|해두세요|필수|각)"), "저장"),
    (re.compile(r"공유(?:해\s*(?:주세요|보세요)|하세요)|(?:친구|지인|동료)\S*\s*(?:태그|소환)"), "공유"),
    (re.compile(r"팔로우(?:하고|해\s*주세요|하세요|하시면|\s*부탁)"), "팔로우"),
    (re.compile(r"프로필\s*(?:링크|상단|의\s*링크)|프로필에\s*(?:있는\s*)?링크|링크는\s*프로필"), "프로필 링크"),
    (re.compile(r"(?:DM|디엠|메시지|메세지)\s*(?:주세요|보내\s*주세요|으로\s*문의|로\s*문의|주시면)"), "DM 요청"),
    (re.compile(r"어떻게\s*생각하세요|댓글로\s*알려\s*주세요|어느\s*쪽|뭐가\s*더\s*(?:좋|나)"), "질문에 답하기"),
    (re.compile(r"(?:신청|구매|예약|주문)(?:은|는)?\s*(?:하세요|해\s*주세요|프로필|링크)"), "신청·구매"),
    (re.compile(r"(?i)\bcomment (?:the word |\")?[A-Z0-9]{2,}\b"), "comment a keyword"),
    (re.compile(r"(?i)\b(?:dm|message) me\b"), "DM me"),
    (re.compile(r"(?i)\bsave (?:this|it)\b"), "save this"),
    (re.compile(r"(?i)\bshare (?:this|it)\b"), "share this"),
    (re.compile(r"(?i)\bfollow (?:me|for)\b"), "follow"),
    (re.compile(r"(?i)\blink in (?:my )?bio\b"), "link in bio"),
]
FILLER_TAGS = {
    "#viral", "#fyp", "#explore", "#explorepage", "#foryou", "#foryoupage", "#trending",
    "#instagood", "#love", "#follow", "#like4like", "#reels", "#reelsinstagram", "#viralreels",
    "#instadaily", "#daily", "#f4f", "#l4l",
    "#맞팔", "#선팔", "#좋반", "#좋아요반사", "#팔로우반사", "#선팔하면맞팔", "#소통", "#소통해요",
    "#일상", "#데일리", "#인친", "#인친환영", "#팔로우", "#좋아요", "#릴스", "#일상스타그램",
}
AD_WORDS_RE = re.compile(
    r"(광고|협찬|유료\s*광고|제작\s*지원|제품\s*(?:을\s*)?제공\s*받|제공\s*받아|지원\s*받아|원고료|"
    r"체험단|#ad\b|#sponsored|sponsored|paid partnership|#sp\b)", re.IGNORECASE)
AD_LABEL_RE = re.compile(r"광고|협찬")


def visible_window(text, budget):
    """피드에 보이는 부분. 인스타그램처럼 낱말 중간에서도 자른다."""
    flat = text.strip()
    return flat if kt.display_width(flat) <= budget else kt.cut_by_width(flat, budget)


def render_box(window, truncated, out=sys.stdout, width=52):
    print("\n  피드에 보이는 부분", file=out)
    print("  +" + "-" * (width + 2) + "+", file=out)
    for line in kt.wrap_by_width(window, width)[:8]:
        print(f"  | {kt.pad_to_width(line, width)} |", file=out)
    tail = "... 더 보기" if truncated else "(캡션 전체가 보인다)"
    print("  +" + "-" * (width + 2 - kt.display_width(tail) - 2) + f" {tail} " + "+", file=out)


def find_asks(text):
    asks, keyword = [], None
    for pattern, name in ASKS:
        m = pattern.search(text)
        if m:
            asks.append(name)
            if name == "댓글 키워드":
                keyword = m.group(1)
    return asks, keyword


def analyse(text, budget=TRUNCATE, keywords=None, keyword=None, ad=False, handle=None):
    text = text.rstrip()
    stripped = text.strip()
    chars = len(stripped)
    lines = stripped.split("\n")
    first_line = lines[0].strip() if lines else ""
    if handle:
        budget = max(20, budget - kt.display_width(handle.lstrip("@")) - 1)
    lang = kt.lang_of(stripped)
    tags = HASHTAG_RE.findall(stripped)
    mentions = MENTION_RE.findall(stripped)
    links = [l for l in LINK_RE.findall(stripped) if not l.startswith("@")]
    emoji = kt.EMOJI_RE.findall(stripped)
    window = visible_window(stripped, budget)
    truncated = kt.display_width(stripped) > budget
    asks, ask_keyword = find_asks(stripped)
    filler = [t for t in tags if t.lower() in FILLER_TAGS]
    keywords = [k.strip() for k in (keywords or []) if k.strip()]
    invisible = kt.invisible_chars(stripped)

    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    add("길이", "FAIL" if chars > LIMIT else "PASS",
        f"{chars} / {LIMIT}자" + (f", {chars - LIMIT}자 넘침" if chars > LIMIT else ""))

    fw = kt.display_width(first_line)
    if not first_line:
        add("첫 줄", "FAIL", "캡션이 빈 줄로 시작한다")
    elif first_line.startswith("#") or first_line.startswith("@"):
        add("첫 줄", "FAIL", "해시태그나 태그로 시작한다. 캡션에서 문장이 가장 값진 자리다")
    elif fw > budget:
        add("첫 줄", "WARN", f"폭 {fw}(한글 약 {fw // 2}자)라 '더 보기' 앞에서 문장 중간이 잘린다. "
                            "궁금하게 끊기면 괜찮고, 꾸밈말에서 끊기면 고친다")
    else:
        add("첫 줄", "PASS", f"폭 {fw}(한글 약 {fw // 2}자), 잘리지 않는다")

    concrete = kt.concrete_markers(window) if lang == "ko" else CONCRETE_EN.findall(window)
    add("확인할 것", "PASS" if concrete else "WARN",
        f"보이는 부분에 숫자·이름 {len(concrete)}개" + (f": {', '.join(concrete[:3])}" if concrete else
                                                     " (누르기 전에 확인할 것이 없다)"))

    if len(tags) > HASHTAG_LIMIT:
        add("해시태그", "FAIL", f"{len(tags)}개. 인스타그램 한도 {HASHTAG_LIMIT}개를 넘는다. 주제를 말하는 것만 남긴다"
            + (f" ({', '.join(filler[:3])}부터 뺀다)" if filler else ""))
    elif filler:
        add("해시태그", "WARN", f"{len(tags)}개 중 {len(filler)}개가 아무것도 설명하지 않는다 "
                              f"({', '.join(filler[:3])}). 주제를 말하는 태그로 바꾼다")
    else:
        add("해시태그", "PASS", f"{len(tags)}개" + (f": {' '.join(tags)}" if tags else ""))

    if tags and any(t in window for t in tags):
        add("태그 위치", "WARN", "보이는 부분에 해시태그가 있다. 피드 자리를 꼬리표에 쓰고 있다")
    elif tags:
        add("태그 위치", "PASS", "해시태그가 '더 보기' 뒤에 있다")

    add("링크", "WARN" if links else "PASS",
        f"{len(links)}개. 캡션 링크는 눌리지 않는다. 프로필 링크, 스토리 링크, DM으로 옮긴다"
        if links else "캡션에 눌리지 않는 링크가 없다")

    if len(asks) == 1:
        add("요청 하나", "PASS", f"요청: {asks[0]}")
    elif not asks:
        add("요청 하나", "WARN", "요청이 없다. 이 게시물이 무엇을 바라는지 정한다")
    else:
        add("요청 하나", "WARN", f"요청이 {len(asks)}개({', '.join(asks)}). 둘이면 없는 것과 같다")

    if ask_keyword or keyword:
        kw = ask_keyword or ""
        problems = []
        if keyword and kw and kw != keyword:
            problems.append(f"캡션의 키워드 '{kw}'와 자동 응답 키워드 '{keyword}'가 다르다")
        if keyword and not kw:
            problems.append(f"캡션에서 '댓글에 ‘{keyword}’를 남겨' 같은 문장을 찾지 못했다")
        if kw and (len(kw) > 10 or kt.EMOJI_RE.search(kw)):
            problems.append(f"키워드 '{kw}'가 길거나 이모지가 있다. 휴대폰으로 치기 쉬운 한 낱말로")
        add("댓글 키워드", "FAIL" if problems and keyword else ("WARN" if problems else "PASS"),
            "; ".join(problems) if problems else f"'{kw}' 한 낱말, 치기 쉽다")

    ad_hits = AD_WORDS_RE.findall(stripped)
    if ad or ad_hits:
        if AD_LABEL_RE.search(first_line):
            add("광고 표기", "PASS", "첫 줄에 '광고' 또는 '협찬'이 있다")
        elif AD_LABEL_RE.search(window):
            add("광고 표기", "WARN", "'더 보기' 앞에는 있지만 첫 줄이 아니다. 첫 줄 맨 앞으로 옮긴다")
        elif AD_LABEL_RE.search(stripped):
            add("광고 표기", "FAIL", "'광고·협찬' 표기가 '더 보기' 뒤에 숨어 있다. 첫 줄 맨 앞에 한국어로 쓴다")
        elif ad_hits:
            add("광고 표기", "WARN", f"'{ad_hits[0]}' 같은 말은 있지만 '광고'나 '협찬'이라는 표기가 없다. "
                                    "영어(#ad, sponsored)만으로는 부족하다. 첫 줄에 한국어로 쓴다")
        else:
            add("광고 표기", "FAIL", "광고·협찬 게시물인데 표기가 없다. 첫 줄 맨 앞에 '광고' 또는 '협찬'을 쓴다")

    add("보이지 않는 문자", "WARN" if invisible else "PASS",
        f"{len(invisible)}개 ({', '.join(sorted(set(n for _, n in invisible))[:3])}). 복사해 온 글에 섞인다. "
        "kig-human의 humanize.py로 지운다" if invisible else "없다")

    if len(mentions) > MENTION_LIMIT:
        add("계정 태그", "WARN", f"@태그 {len(mentions)}개. {MENTION_LIMIT}개를 넘으면 게시가 막힐 수 있다")

    density = len(emoji) * 100 / max(chars, 1)
    add("이모지", "WARN" if density > 4 else "PASS",
        f"{len(emoji)}개, 100자당 {density:.1f}개" + (" (장식처럼 읽힌다)" if density > 4 else ""))

    if keywords:
        low = stripped.lower()
        nospace = re.sub(r"\s", "", low)
        win = window.lower()
        found, loose, missing = [], [], []
        for k in keywords:
            kl = k.lower()
            if kl in low:
                found.append(k)
            elif re.sub(r"\s", "", kl) in nospace:
                loose.append(k)
            else:
                missing.append(k)
        in_window = [k for k in found if k.lower() in win]
        status = "PASS" if not missing else ("WARN" if (found or loose) else "FAIL")
        detail = f"{len(found) + len(loose)}/{len(keywords)}개 있음"
        if found:
            detail += f", 보이는 부분에 {len(in_window)}개"
        if loose:
            detail += f". 띄어쓰기만 다름: {', '.join(loose)} (사람들이 치는 꼴로 하나는 맞춘다)"
        if missing:
            detail += f". 없음: {', '.join(missing)}"
        add("검색어", status, detail)

    fails = sum(1 for c in checks if c["status"] == "FAIL")
    warns = sum(1 for c in checks if c["status"] == "WARN")
    verdict = "FIX" if fails else ("REVIEW" if warns else "READY")
    return {
        "characters": chars, "limit": LIMIT, "truncate_width": budget,
        "visible": window, "truncated": truncated,
        "first_line_width": fw,
        "hashtags": tags, "mentions": mentions, "links": links,
        "emoji": len(emoji), "asks": asks, "comment_keyword": ask_keyword,
        "invisible": len(invisible),
        "checks": checks, "verdict": verdict,
    }


VERDICT_KO = {"FIX": "고칠 것 있음", "REVIEW": "검토", "READY": "준비됨"}
STATUS_KO = {"PASS": "통과", "WARN": "주의", "FAIL": "실패"}


def render(a, out=sys.stdout):
    head = (f"캡션 점검 · {a['characters']} / {a['limit']}자 · 해시태그 {len(a['hashtags'])}개 · "
            f"요청 {len(a['asks'])}개")
    print("\n" + head, file=out)
    print("=" * 66, file=out)
    render_box(a["visible"], a["truncated"], out=out)
    print("", file=out)
    for c in a["checks"]:
        print(f"  {kt.pad_to_width(STATUS_KO[c['status']], 5)} {kt.pad_to_width(c['check'], 15)} {c['detail']}",
              file=out)
    print("-" * 66, file=out)
    print(f"  결과  {VERDICT_KO[a['verdict']]}\n", file=out)


def main():
    kt.setup_stdout()
    ap = argparse.ArgumentParser(description="인스타그램 캡션을 점검한다.")
    ap.add_argument("input", nargs="?", default="-", help="캡션 파일, 또는 -")
    ap.add_argument("--truncate", type=int, default=TRUNCATE,
                    help=f"'더 보기' 앞에 보이는 폭, 한글은 2로 센다 (기본 {TRUNCATE})")
    ap.add_argument("--handle", help="계정 이름. 피드 첫 줄에서 계정 이름 폭만큼 뺀다")
    ap.add_argument("--keywords", default="", help="찾히고 싶은 검색어, 쉼표로 구분")
    ap.add_argument("--keyword", help="댓글 자동 응답(ManyChat 등)에 등록한 키워드")
    ap.add_argument("--ad", action="store_true", help="광고·협찬 게시물이다")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    a = analyse(kt.read_text(args.input), budget=args.truncate, keywords=args.keywords.split(","),
                keyword=args.keyword, ad=args.ad, handle=args.handle)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)
    sys.exit(0 if a["verdict"] == "READY" else 1)


if __name__ == "__main__":
    main()
