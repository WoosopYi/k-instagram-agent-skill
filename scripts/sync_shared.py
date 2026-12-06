#!/usr/bin/env python3
"""shared/kig_text.py를 도구가 있는 스킬 폴더마다 복사한다.

스킬 폴더 하나만 복사해 가도 도구가 돌게 하려고 같은 사본을 둔다.
원본은 shared/kig_text.py 하나다. 고친 뒤 이 스크립트를 돌린다.
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "shared", "kig_text.py")
TARGETS = ["kig-reel", "kig-caption", "kig-human", "kig-viral", "kig-audit"]


def main():
    for name in TARGETS:
        dest = os.path.join(ROOT, "skills", name, "kig_text.py")
        shutil.copyfile(SOURCE, dest)
        print(f"copied -> skills/{name}/kig_text.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
