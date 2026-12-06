"""
kig_text.py - 한국어와 영어가 섞인 인스타그램 글을 세고 재는 공통 함수.

이 파일의 원본은 shared/kig_text.py 하나다. 각 스킬 폴더에 같은 사본이 들어가는
이유는 스킬 폴더 하나만 복사해 가도 도구가 돌게 하려는 것이다. 고칠 때는 원본을
고치고 `python3 scripts/sync_shared.py`로 사본을 맞춘다. 테스트가 사본이 같은지
확인한다.

표준 라이브러리만 쓴다. 네트워크에 접속하지 않는다.
"""

from __future__ import annotations

import io
import re
import sys
import unicodedata

HANGUL_RE = re.compile(r"[가-힣]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’-]*")
DIGIT_GROUP_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
EOJEOL_STRIP = "\"'“”‘’()[]{}<>「」『』《》〈〉.,!?;:…·~-—–/"

# 한국어 숫자 말과 단위. "세 가지", "두 번", "열 명", "한 달", "삼십 분".
# 한 글자 한자어 수(일·이·삼·사…)는 '이번', '사장', '이곳' 같은 말과 헷갈려서 뺀다.
KO_NUMBER_WORDS = (
    r"(?<![가-힣])(?:다섯|여섯|일곱|여덟|아홉|열한|열두|스무|서른|마흔|"
    r"한|두|세|네|열|쉰|십|백|천|만|억|반)"
)
KO_COUNTERS = (
    r"(?:가지|개|명|분|번|배|살|곳|장|권|편|잔|병|벌|켤레|채|대|마리|송이|줄|건|회|통|판|"
    r"시간|초|일|주|주일|달|개월|년|원|만원|억원|퍼센트|프로|단계|위|등|층|평)"
)
# 단위 뒤에는 조사가 붙을 수 있다('세 가지를', '한 줄을'). '육개장'처럼 다른 말이 이어지면 수가 아니다.
KO_AFTER_COUNTER = (
    r"(?=(?:을|를|이|가|은|는|의|에|로|으로|와|과|도|만|씩|째|짜리|마다|동안|만에|안에|뒤|후|전|"
    r"이면|이나|이요|입니다|이에요|예요|요)?(?![가-힣]))"
)
KO_NUMBER_RE = re.compile(KO_NUMBER_WORDS + r"\s?" + KO_COUNTERS + KO_AFTER_COUNTER)
# 숫자 없이 기간을 말하는 낱말: 하루, 이틀, 열흘, 보름, 석 달.
KO_DURATION_RE = re.compile(
    r"(?<![가-힣])(?:하루|이틀|사흘|나흘|닷새|엿새|이레|열흘|보름|일주일|석\s?달|넉\s?달|반년)" + KO_AFTER_COUNTER)
UNIT_NUMBER_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s?"
    r"(?:%|퍼센트|배|원|만\s?원|천\s?원|억\s?원|만|천|억|명|개|번|곳|장|권|분|초|시간|일|주|"
    r"개월|달|년|살|위|단계|평|층|㎡|m²|m|cm|mm|km|kg|g|k|K|x|X)?(?![A-Za-z])"
)
# 대문자나 숫자가 섞인 영문 낱말은 이름(브랜드, 제품, 모델)일 가능성이 높다.
NAME_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9.])(?:[A-Z][A-Za-z0-9]*[A-Z0-9][A-Za-z0-9]*|[A-Z][a-z]{2,}|[0-9]+[A-Za-z]+[A-Za-z0-9]*)(?![A-Za-z])")
GENERIC_ACRONYMS = {"AI", "SNS", "DM", "OK", "TV", "PC", "IT", "UI", "UX", "CTA"}
QUOTED_RE = re.compile(r"[‘“「『\"'][^‘’“”「」『』\"'\n]{1,30}[’”」』\"']")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\u2190-\u21FF\uFE0F]")

# 문장 뒤의 조사. 긴 것부터 뗀다. 남는 말이 두 글자 이상일 때만 뗀다.
JOSA = sorted([
    "에서부터", "으로부터", "에게서", "한테서", "이라고", "이라는", "이라서", "이랑",
    "에서는", "에게는", "으로는", "까지는", "부터는", "에서도", "에게도", "으로도",
    "라고", "라는", "으로", "에서", "에게", "한테", "까지", "부터", "처럼", "보다",
    "하고", "이나", "이며", "이고", "에는", "에도", "로는", "로도", "만큼", "마다",
    "은", "는", "이", "가", "을", "를", "에", "의", "와", "과", "도", "만", "로", "랑", "나",
], key=len, reverse=True)

# 사람이 빈 줄을 만들려고 일부러 넣는 문자. 그 줄에 다른 글자가 없으면 지우지 않는다.
FUNCTIONAL_BLANKS = {"\u3164", "\u2800"}  # 한글 채움 문자(\u3164), 점자 빈칸(\u2800)


def setup_stdout() -> None:
    """Windows 콘솔에서도 한글이 깨지지 않게 출력 인코딩을 UTF-8로 맞춘다."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        try:
            if (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, io.UnsupportedOperation):
            pass


def read_text(path: str) -> str:
    """파일이나 표준 입력('-')을 읽는다.

    엑셀에서 저장한 CSV는 UTF-8 BOM이 붙거나, 한국어 Windows에서는 CP949로
    저장된다. 둘 다 읽는다.
    """
    if path == "-":
        data = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read()
    else:
        with open(path, "rb") as fh:
            data = fh.read()
    if isinstance(data, str):
        return data.lstrip("\uFEFF")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def hangul_count(text: str) -> int:
    return len(HANGUL_RE.findall(text))


def latin_words(text: str) -> list[str]:
    return LATIN_WORD_RE.findall(text)


def lang_of(text: str) -> str:
    """한국어 글이면 'ko', 영어 글이면 'en'.

    한글 한 음절은 영문 두세 글자만큼의 말을 담는다. 그래서 한글 글자에 2.5를
    곱해 비교한다. 'ChatGPT랑 Canva로 세 가지'는 한국어 문장으로 본다.
    """
    ko = hangul_count(text) * 2.5
    en = sum(len(w) for w in latin_words(text))
    if ko == 0 and en == 0:
        return "ko"
    return "ko" if ko / (ko + en) >= 0.4 else "en"


def eojeol(text: str) -> list[str]:
    """띄어쓰기 단위(어절). 앞뒤 문장부호를 뗀다."""
    out = []
    for tok in text.split():
        tok = tok.strip(EOJEOL_STRIP)
        if tok:
            out.append(tok)
    return out


def strip_josa(token: str) -> str:
    """'계약서를' -> '계약서'. 조사를 떼고 남는 말이 두 글자 미만이면 그대로 둔다."""
    for j in JOSA:
        if token.endswith(j) and len(token) - len(j) >= 2:
            if token[-len(j) - 1].isdigit() and j in ("만", "이", "가", "나"):
                return token  # '1,800만'의 '만'은 조사가 아니라 수다
            return token[: -len(j)]
    return token


def number_syllables(token: str) -> float:
    """숫자를 소리 내어 읽을 때의 음절 수를 어림한다. '2026' -> 약 5음절."""
    digits = re.sub(r"\D", "", token)
    return len(digits) * 1.3 + (0.5 if "." in token else 0.0)


def spoken_seconds(text: str, sps: float = 5.5, wpm: float = 165.0) -> float:
    """말로 읽는 데 걸리는 시간(초)의 어림값.

    한국어는 초당 음절(sps, 기본 5.5 = 분당 330음절), 영어는 분당 단어(wpm)로 잰다.
    숫자는 읽는 음절 수로 바꿔 한국어 속도로 더한다. 실제 속도는 사람마다 다르니
    자기 녹음으로 한 번 재서 --spm, --wpm으로 맞춘다.
    """
    ko = hangul_count(text)
    en = len(latin_words(text))
    nums = sum(number_syllables(t) for t in DIGIT_GROUP_RE.findall(text))
    return ko / sps + nums / sps + en / (wpm / 60.0)


def reading_seconds(text: str, cps_ko: float = 12.0, cps_en: float = 17.0) -> float:
    """화면 글자를 눈으로 읽는 데 걸리는 시간(초)의 어림값.

    한국어 자막은 초당 12자 안팎이 편하게 읽히는 상한으로 흔히 쓰인다. 영어는 17자.
    공백은 세지 않는다.
    """
    chars = len(re.sub(r"\s", "", text))
    cps = cps_ko if lang_of(text) == "ko" else cps_en
    return chars / cps


def display_width(text: str) -> int:
    """화면에서 차지하는 폭. 한글·한자 같은 넓은 글자는 2, 나머지는 1, 결합 문자는 0."""
    w = 0
    for ch in text:
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def cut_by_width(text: str, budget: int) -> str:
    """폭 budget까지만 남긴다. 인스타그램처럼 낱말 중간에서도 자른다."""
    out, w = [], 0
    for ch in text:
        cw = display_width(ch)
        if w + cw > budget:
            break
        out.append(ch)
        w += cw
    return "".join(out)


def wrap_by_width(text: str, width: int) -> list[str]:
    """폭 기준 줄바꿈. 띄어쓰기에서 끊고, 너무 긴 어절은 글자 단위로 끊는다."""
    lines: list[str] = []
    for para in text.split("\n"):
        line, lw = "", 0
        for word in para.split(" "):
            ww = display_width(word)
            sep = 1 if line else 0
            if lw + sep + ww <= width:
                line = f"{line} {word}" if line else word
                lw += sep + ww
                continue
            if line:
                lines.append(line)
            while display_width(word) > width:
                head = cut_by_width(word, width)
                lines.append(head)
                word = word[len(head):]
            line, lw = word, display_width(word)
        lines.append(line)
    return lines


def pad_to_width(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def concrete_markers(text: str) -> list[str]:
    """확인할 수 있는 것: 숫자(단위 포함), 한국어 수량 표현, 영문 이름, 따옴표로 집은 말."""
    found: list[str] = []
    for m in UNIT_NUMBER_RE.finditer(text):
        tok = m.group(0).strip()
        line_start = text.rfind("\n", 0, m.start()) + 1
        if text[line_start:m.start()].strip() == "" and text[m.end():m.end() + 1] in (".", ")"):
            continue  # '1. 재료' 같은 목록 번호는 확인할 것이 아니다
        if tok:
            found.append(tok)
    found += [m.group(0) for m in KO_NUMBER_RE.finditer(text)]
    found += [m.group(0) for m in KO_DURATION_RE.finditer(text)]
    found += [m.group(0) for m in NAME_TOKEN_RE.finditer(text) if m.group(0) not in GENERIC_ACRONYMS]
    found += [m.group(0) for m in QUOTED_RE.finditer(text)]
    seen, out = set(), []
    for f in found:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def invisible_chars(text: str) -> list[tuple[int, str]]:
    """보이지 않는 문자의 (위치, 이름). 빈 줄을 만들려고 혼자 놓인 \u3164/\u2800는 뺀다."""
    out = []
    lines = text.split("\n")
    pos = 0
    for line in lines:
        blank_helper = line.strip() != "" and all(c in FUNCTIONAL_BLANKS or c.isspace() for c in line)
        for i, ch in enumerate(line):
            if ch in FUNCTIONAL_BLANKS:
                if blank_helper:
                    continue
                out.append((pos + i, unicodedata.name(ch, hex(ord(ch)))))
            elif unicodedata.category(ch) == "Cf" or ch in "\u00A0\u202F\u2007\u3000":
                out.append((pos + i, unicodedata.name(ch, hex(ord(ch)))))
        pos += len(line) + 1
    return out


def sentences(text: str) -> list[str]:
    """문장 나누기. 마침표·물음표·느낌표·줄바꿈에서 끊는다."""
    parts = re.findall(r"[^.!?。\n]+[.!?。]*", text)
    return [p.strip() for p in parts if p.strip()]
