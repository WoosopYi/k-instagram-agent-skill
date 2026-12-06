"""도구 테스트. 표준 라이브러리 unittest만 쓴다.

    python3 -m unittest discover -s tests -v
"""
import filecmp
import importlib.util
import io
import json
import os
import re
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")


def write(path, data):
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as fh:
        fh.write(data)


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load(skill, name):
    path = os.path.join(SKILLS, skill, name + ".py")
    sys.path.insert(0, os.path.join(SKILLS, skill))
    spec = importlib.util.spec_from_file_location(f"{skill}_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


kt = load("kig-reel", "kig_text")
hookscore = load("kig-reel", "hookscore")
beats = load("kig-reel", "beats")
safezone = load("kig-reel", "safezone")
caption = load("kig-caption", "caption")
humanize = load("kig-human", "humanize")
detect = load("kig-human", "detect")
swipe = load("kig-viral", "swipe")
insights = load("kig-audit", "insights")
LEX = read_json(os.path.join(SKILLS, "kig-human", "slop.json"))


class SharedCopies(unittest.TestCase):
    def test_copies_match_source(self):
        src = os.path.join(ROOT, "shared", "kig_text.py")
        for skill in ["kig-reel", "kig-caption", "kig-human", "kig-viral", "kig-audit"]:
            copy = os.path.join(SKILLS, skill, "kig_text.py")
            self.assertTrue(filecmp.cmp(src, copy, shallow=False),
                            f"{skill}/kig_text.py가 shared와 다르다. scripts/sync_shared.py를 돌린다")


class KoreanText(unittest.TestCase):
    def test_lang(self):
        self.assertEqual(kt.lang_of("ChatGPT랑 Canva로 세 가지"), "ko")
        self.assertEqual(kt.lang_of("I love 김치 so much"), "en")

    def test_concrete_markers(self):
        self.assertIn("세 가지", kt.concrete_markers("세 가지를 기억하세요"))
        self.assertIn("1,800만 원", kt.concrete_markers("1,800만 원을 날렸습니다"))
        self.assertIn("열흘", kt.concrete_markers("열흘 뒤에 메일이 왔다"))
        self.assertEqual(kt.concrete_markers("이번 영상에서는"), [])
        self.assertEqual(kt.concrete_markers("육개장 한 그릇"), [])
        self.assertNotIn("1", kt.concrete_markers("1. 달걀 2개를 나눈다"))
        self.assertNotIn("AI", kt.concrete_markers("AI로 만든 영상"))

    def test_josa(self):
        self.assertEqual(kt.strip_josa("계약서를"), "계약서")
        self.assertEqual(kt.strip_josa("1,800만"), "1,800만")
        self.assertEqual(kt.strip_josa("아이"), "아이")

    def test_width(self):
        self.assertEqual(kt.display_width("한글"), 4)
        self.assertEqual(kt.display_width("ab"), 2)

    def test_invisible_keeps_blank_line_helpers(self):
        self.assertEqual(kt.invisible_chars("첫 줄\n\u3164\n둘째 줄"), [])
        self.assertEqual(len(kt.invisible_chars("글자\u200B사이")), 1)

    def test_read_text_cp949_and_bom(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.csv"), os.path.join(d, "b.csv")
            open(a, "wb").write("제목,조회수\n".encode("cp949"))
            open(b, "wb").write("\uFEFF제목,조회수\n".encode("utf-8"))
            self.assertTrue(kt.read_text(a).startswith("제목"))
            self.assertTrue(kt.read_text(b).startswith("제목"))


class Hooks(unittest.TestCase):
    def setUp(self):
        self.d = read_json(os.path.join(SKILLS, "kig-reel", "hooks.json"))
        self.formulas = swipe.load_formulas(os.path.join(SKILLS, "kig-reel", "hooks.json"))

    def test_every_korean_example_names_its_own_formula(self):
        for h in self.d["hooks"]:
            fid, _ = swipe.classify(h["example"], self.formulas)
            self.assertEqual(fid, h["id"], f"#{h['id']} {h['name']}: {h['example']}")

    def test_korean_greeting_is_a_dealbreaker(self):
        _, overall, verdict, flags = hookscore.run("안녕하세요 오늘은 분해도를 소개해 드리려고 합니다")
        self.assertEqual(verdict, "WEAK")
        self.assertTrue(any("인사" in f for f in flags))

    def test_korean_length_is_measured(self):
        results, *_ = hookscore.run("3D 모델 하나로 분해도 영상을 만들었습니다")
        secs = float(re.search(r"약 ([\d.]+)초", results["LENGTH"][1]).group(1))
        self.assertGreater(secs, 2.0)

    def test_strong_korean_hook(self):
        _, overall, verdict, _ = hookscore.run("계약서 한 줄을 안 써서 1,800만 원을 날렸습니다")
        self.assertEqual(verdict, "STRONG")

    def test_english_unchanged(self):
        _, _, verdict, flags = hookscore.run("Hey guys, today I want to talk about content strategy")
        self.assertEqual(verdict, "WEAK")
        self.assertTrue(flags)


class Beats(unittest.TestCase):
    SCRIPT = ("계약서 한 줄을 안 써서 1,800만 원을 날렸습니다.\n"
              "그때부터 모든 계약서에 이 문장을 넣습니다.\n"
              "전체 문장이 필요하면 댓글에 계약서라고 남겨 주세요.\n")

    def test_spoken_korean_takes_real_time(self):
        a = beats.analyse(self.SCRIPT)
        self.assertGreater(a["total_seconds"], 8)

    def test_loop_found_through_particles(self):
        a = beats.analyse(self.SCRIPT)
        self.assertTrue(any("계약서" in n and n.startswith("고리:") for n in a["notes"]))

    def test_silent_mode_uses_reading_time(self):
        a = beats.analyse("지붕\n입면\n뼈대\n", silent=True)
        self.assertTrue(all(b["dur"] >= beats.MIN_CARD for b in a["beats"]))
        self.assertTrue(any("요청이 없다" in n for n in a["notes"]))


class Caption(unittest.TestCase):
    def test_korean_hashtags_and_keyword(self):
        text = "첫 줄입니다.\n\n댓글에 ‘분해도’를 남겨 주시면 DM으로 보내 드립니다.\n\n#분해도 #액소노메트릭 #건축 #planby #다이어그램"
        a = caption.analyse(text, keyword="분해도")
        self.assertEqual(len(a["hashtags"]), 5)
        self.assertEqual(a["comment_keyword"], "분해도")
        self.assertEqual(a["asks"], ["댓글 키워드"])
        kw = next(c for c in a["checks"] if c["check"] == "댓글 키워드")
        self.assertEqual(kw["status"], "PASS")

    def test_keyword_mismatch_fails(self):
        a = caption.analyse("댓글에 '분해'를 남겨 주세요", keyword="분해도")
        kw = next(c for c in a["checks"] if c["check"] == "댓글 키워드")
        self.assertEqual(kw["status"], "FAIL")

    def test_six_tags_fail(self):
        a = caption.analyse("본문\n#a #b #c #d #e #f")
        self.assertEqual(next(c for c in a["checks"] if c["check"] == "해시태그")["status"], "FAIL")

    def test_ad_disclosure_position(self):
        hidden = "맛있는 팬케이크.\n" + "설명 " * 60 + "\n#협찬"
        self.assertEqual(next(c for c in caption.analyse(hidden)["checks"] if c["check"] == "광고 표기")["status"], "FAIL")
        front = "[광고] 맛있는 팬케이크.\n본문"
        self.assertEqual(next(c for c in caption.analyse(front, ad=True)["checks"] if c["check"] == "광고 표기")["status"], "PASS")

    def test_korean_link_flagged(self):
        a = caption.analyse("레시피는 www.example.co.kr/recipe 에")
        self.assertEqual(next(c for c in a["checks"] if c["check"] == "링크")["status"], "WARN")

    def test_window_by_width(self):
        a = caption.analyse("가" * 100)
        self.assertLessEqual(kt.display_width(a["visible"]), caption.TRUNCATE)
        self.assertEqual(len(a["visible"]), caption.TRUNCATE // 2)


class Humanize(unittest.TestCase):
    def test_korean_quotes_kept_and_passive_fixed(self):
        clean, report = humanize.humanize("댓글에 ‘분해도’를 남기면 보내 드립니다.\n사진이 보여지는 방식이 되어집니다.", LEX)
        self.assertIn("‘분해도’", clean)
        self.assertIn("보이는", clean)
        self.assertIn("됩니다", clean)

    def test_invisible_removed_but_blank_helper_kept(self):
        clean, _ = humanize.humanize("첫 줄\u200B입니다\n\u3164\n둘째 줄", LEX)
        self.assertNotIn("\u200B", clean)
        self.assertIn("\n\u3164\n", clean)

    def test_hashtag_wall_only_above_five(self):
        _, r5 = humanize.humanize("본문입니다.\n#a #b #c #d #e", LEX)
        _, r6 = humanize.humanize("본문입니다.\n#a #b #c #d #e #f", LEX)
        self.assertFalse(any("해시태그" in s["name"] for s in r5["structures"]))
        self.assertTrue(any("해시태그" in s["name"] for s in r6["structures"]))

    def test_doing_so_softener(self):
        clean, _ = humanize.humanize("오늘은 순서를 설명하도록 하겠습니다.", LEX)
        self.assertIn("설명하겠습니다", clean)


class Detect(unittest.TestCase):
    AI = ("여러분, 업무 시간 때문에 고민해 보신 적 있으신가요? 오늘은 다양한 AI 툴에 대해 알아보도록 하겠습니다. "
          "단순히 편리한 도구가 아니라, 여러분의 업무를 혁신적으로 바꿔 줄 강력한 솔루션입니다. "
          "이 도구들은 업무에 있어서 중요한 역할을 합니다. 이를 통해 더 많은 시간을 가질 수 있습니다. "
          "시간 관리, 집중력, 그리고 생산성 모두 좋아질 수 있습니다. 결론적으로 AI는 이제 필수입니다. "
          "도움이 되셨길 바랍니다! 저장 필수! 좋아요와 팔로우 부탁드려요")
    HUMAN = ("지난주 화요일에 견적서 37장을 새 양식으로 옮겼습니다. 한 장에 9분 걸렸어요. "
             "예전 양식은 칸이 41개였는데 지금은 12개입니다. 손님이 가장 많이 묻던 건 배송비였고, "
             "그 칸을 맨 위로 올렸더니 문의 전화가 하루 6통에서 2통으로 줄었습니다. "
             "아직 고칠 게 남았어요. 부가세 칸이 두 줄로 밀리는 문제는 다음 주에 봅니다.")

    def test_ai_scores_lower_than_human(self):
        _, ai, _, lang = detect.run(self.AI, LEX)
        _, human, _, _ = detect.run(self.HUMAN, LEX)
        self.assertEqual(lang, "ko")
        self.assertLess(ai, human)
        self.assertLess(ai, 50)

    def test_korean_quotes_not_fingerprint(self):
        score, _ = detect.fingerprint("‘분해도’와 “도면”… 그리고 · 가운뎃점", "ko")
        self.assertEqual(score, 100.0)


class Swipe(unittest.TestCase):
    def test_korean_header_and_units(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.tsv")
            write(p, "계정\t팔로워\t중앙값\t조회수\t훅\n@a\t2.1만\t3200\t9.6만\t아직도 엑셀에 옮기세요?\n")
            rows = swipe.read_rows(p)
        self.assertEqual(rows[0]["followers"], 21000)
        self.assertEqual(rows[0]["views"], 96000)
        a = swipe.analyse(rows, swipe.load_formulas(swipe.HOOKS))
        self.assertEqual(a["reels"][0]["formula_id"], 27)
        self.assertAlmostEqual(a["reels"][0]["outlier"], 30.0)


class Insights(unittest.TestCase):
    CSV = ("제목,형식,공식,길이(초),조회수,도달,저장,공유,팔로우,건너뛰기 비율,비팔로워 비율\n"
           "A,릴스,아직도,19,20000,18000,400,260,24,33,82\n"
           "B,릴스,서론,41,2000,1900,40,7,2,71,22\n"
           "C,캐러셀,n가지,,5000,4600,300,50,15,,40\n")

    def test_parse_and_compute(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "i.csv")
            write(p, self.CSV.encode("cp949"))
            rows = insights.read_rows(p)
        a = insights.analyse(rows)
        self.assertEqual(a["n"], 3)
        top = a["top"][0]
        self.assertEqual(top["title"], "A")
        self.assertAlmostEqual(top["outlier"], 4.0)
        self.assertAlmostEqual(top["hold"], 67.0)
        self.assertTrue(any(d["title"] == "B" and d["kind"] == "훅" for d in a["diagnoses"]))

    def test_template(self):
        self.assertIn("조회수", ",".join(insights.TEMPLATE_HEADER))


class SafeZone(unittest.TestCase):
    def test_png(self):
        for kind, g in safezone.GUIDES.items():
            data = safezone.render_png(g)
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), g["size"])


if __name__ == "__main__":
    unittest.main()
