# k-instagram-agent-skill: Codex 사용법

이 저장소는 한국어 인스타그램 운영 스킬 13종이다. 스킬 문서는 `skills/kig-*/SKILL.md`에 있다.

- 사용자 요청에 맞는 스킬 문서를 먼저 읽고 그대로 따른다.
  - 릴스 대본·훅: `skills/kig-reel/SKILL.md`
  - 캡션: `skills/kig-caption/SKILL.md`
  - AI 티 걷어 내기: `skills/kig-human/SKILL.md`
  - 참고 릴스 조사: `skills/kig-viral/SKILL.md`
  - 사후 점검: `skills/kig-audit/SKILL.md`
  - 캐러셀, 스토리, 프로필, 계획, 댓글, 답글, DM, 재가공: 같은 규칙의 `skills/kig-<이름>/SKILL.md`
- 스킬 문서의 `python3 hookscore.py` 같은 명령은 그 스킬 폴더 안에서 돌린다(예: `python3 skills/kig-reel/hookscore.py`).
- 사용자 데이터는 `~/.k-instagram/`(또는 `K_INSTAGRAM_HOME`)에 둔다: `voice.md`, `swipe.md`, `log.md`, `plan.md`, `insights.csv`, `audit.md`.
- 아무것도 게시하지 않는다. 인스타그램에 로그인하지 않고, 자동으로 댓글·팔로우·DM을 보내지 않는다. 결과는 사용자가 붙여 넣을 수 있는 글로 준다.
- 사용자 이름으로 나가는 숫자, 고객, 결과를 지어내지 않는다. 모르면 `{{숫자}}`로 두고 묻는다.

개발할 때:

- 테스트: `python3 -m unittest discover -s tests`
- `shared/kig_text.py`를 고치면 `python3 scripts/sync_shared.py`로 사본을 맞춘다.
- 도구는 표준 라이브러리만 쓴다. Python 3.9에서 돌아야 한다.
