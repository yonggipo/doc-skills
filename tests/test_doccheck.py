#!/usr/bin/env python3
"""검사 스크립트와 훅이 규칙대로 동작하는지 확인한다

의존성이 없다, 레포 최상위에서 `python3 -m unittest discover tests` 로 실행한다
한 번 고친 결함은 회귀를 막으려고 사례로 남긴다
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))

import doccheck  # noqa: E402
import posttool  # noqa: E402
import session  # noqa: E402


class Base(unittest.TestCase):
    """임시 폴더에 문서를 쓰고 검사하는 공통 도구"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, text: str, name: str = "doc.md") -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def rules(self, text: str, **kwargs) -> list[str]:
        """검출된 규칙 이름을 줄 번호 순서로 돌려준다"""
        return [f.rule for f in doccheck.check(self.write(text), **kwargs)]

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        """명령줄 실행 결과와 출력을 돌려준다"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = doccheck.main(argv)
        return code, out.getvalue(), err.getvalue()


# MARK: - 줄표
class EmDashTest(Base):
    def test_산문의_줄표를_검출한다(self) -> None:
        self.assertEqual(self.rules("앞 — 뒤"), ["em-dash"])

    def test_표_칸에_홀로_있는_줄표는_값이므로_통과한다(self) -> None:
        self.assertEqual(self.rules("| 홈페이지 | — |\n| --- | --- |\n| 값 | — |"), [])

    def test_같은_표_줄에_섞여_있으면_진짜_줄표만_센다(self) -> None:
        self.assertEqual(self.rules("| — | 앞 — 뒤 |"), ["em-dash"])

    def test_인라인_코드_안의_줄표는_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("`앞 — 뒤` 를 쓴다"), [])


# MARK: - 제목
class HeadingTest(Base):
    def test_의문사가_있는_의문형_제목을_검출한다(self) -> None:
        self.assertEqual(self.rules("## 무엇을 적나"), ["heading-not-noun"])

    def test_서술형_제목을_검출한다(self) -> None:
        self.assertEqual(self.rules("## 줄표를 쓰지 않는다"), ["heading-not-noun"])

    def test_명사구_제목은_통과한다(self) -> None:
        self.assertEqual(self.rules("## 캐시 유지 시간"), [])

    def test_몇_가지는_의문사로_보지_않는다(self) -> None:
        self.assertEqual(self.rules("## 몇 가지 선택지 가운데 하나"), [])

    def test_제목_끝의_홀로_선_수사를_검출한다(self) -> None:
        self.assertEqual(self.rules("## 담는 것 여섯"), ["heading-bare-numeral"])

    def test_수사_뒤에_단위_명사가_오면_통과한다(self) -> None:
        self.assertEqual(self.rules("## 다섯 가지 원칙"), [])

    def test_조사가_붙은_명사_뒤의_수사는_통과한다(self) -> None:
        self.assertEqual(self.rules("## 필수 항목은 여섯"), [])


# MARK: - 표 칸
class TableCellTest(Base):
    def test_상한을_넘긴_칸을_검출한다(self) -> None:
        긴칸 = "가" * 31
        self.assertEqual(self.rules(f"| 항목 | {긴칸} |"), ["table-cell-long"])

    def test_상한을_넘겨_주면_통과한다(self) -> None:
        긴칸 = "가" * 31
        self.assertEqual(self.rules(f"| 항목 | {긴칸} |", limit=40), [])

    def test_인라인_코드는_글자_수에서_뺀다(self) -> None:
        self.assertEqual(self.rules(f"| 항목 | `{'a' * 40}` |"), [])


# MARK: - 줄 길이
class LineLongTest(Base):
    def test_상한을_넘긴_줄을_검출한다(self) -> None:
        self.assertEqual(self.rules("가" * 81), ["line-long"])

    def test_상한_이하의_줄은_통과한다(self) -> None:
        self.assertEqual(self.rules("가" * 80), [])

    def test_목록_표시와_굵게_표시는_글자_수에서_뺀다(self) -> None:
        self.assertEqual(self.rules("- **" + "가" * 78 + "**"), [])
        self.assertEqual(self.rules("- [ ] " + "가" * 80), [])

    def test_인라인_코드는_글자_수에서_뺀다(self) -> None:
        self.assertEqual(self.rules("가" * 70 + f" `{'a' * 40}`"), [])

    def test_표_줄과_제목은_검사하지_않는다(self) -> None:
        self.assertNotIn("line-long", self.rules("# " + "가" * 90))
        self.assertEqual(self.rules("| 항목 |\n| --- |\n| 나 |"), [])

    def test_코드_블록_안은_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("```text\n" + "가" * 120 + "\n```"), [])

    def test_상한을_넘겨_주면_통과한다(self) -> None:
        self.assertEqual(self.rules("가" * 81, line_limit=100), [])

    def test_명령줄에서_상한을_바꾼다(self) -> None:
        path = self.write("가" * 81)
        code, out, _ = self.run_main([str(path), "--max-line", "100", "--fail-on", "warning"])
        self.assertEqual((code, out), (0, ""))


# MARK: - 문단과 줄바꿈
class ParagraphTest(Base):
    def test_네_줄을_넘는_문단을_검출한다(self) -> None:
        문단 = "\n".join(f"{n}째 줄입니다  " for n in "일이삼사오")
        self.assertIn("paragraph-cram", self.rules(문단))

    def test_네_줄_문단은_통과한다(self) -> None:
        문단 = "\n".join(f"{n}째 줄입니다  " for n in "일이삼사")
        self.assertEqual(self.rules(문단), [])

    def test_코드_블록이_앞뒤_문단을_가른다(self) -> None:
        self.assertEqual(self.rules("설명입니다\n```text\ncode\n```\n다음 설명입니다"), [])


class SoftBreakTest(Base):
    def test_문단_안_줄바꿈에_공백이_없으면_검출한다(self) -> None:
        self.assertEqual(self.rules("첫 줄입니다\n둘째 줄입니다"), ["soft-break"])

    def test_공백_두_칸이_있으면_통과한다(self) -> None:
        self.assertEqual(self.rules("첫 줄입니다  \n둘째 줄입니다"), [])

    def test_인라인_코드로_시작하는_줄도_검사한다(self) -> None:
        self.assertEqual(self.rules("`session.py` 가 넣습니다\n다음 줄입니다"), ["soft-break"])

    def test_목록_항목에_이어지는_줄도_검사한다(self) -> None:
        self.assertEqual(self.rules("- 첫 줄입니다\n  이어지는 줄입니다"), ["soft-break"])

    def test_인용_블록_안의_줄도_검사한다(self) -> None:
        self.assertEqual(self.rules("> 첫 줄입니다\n> 둘째 줄입니다"), ["soft-break"])

    def test_이어지는_목록_항목은_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("- 첫 항목입니다\n- 둘째 항목입니다"), [])


# MARK: - 문장
class SentenceTest(Base):
    def test_한_줄에_두_문장을_검출한다(self) -> None:
        self.assertIn("line-multi-sentence", self.rules("설치한다. 다음을 본다."))

    def test_다음_문장이_굵게_표시로_시작해도_검출한다(self) -> None:
        self.assertIn("line-multi-sentence", self.rules("설치한다. **주의** 사항이다"))

    def test_다음_문장이_숫자로_시작해도_검출한다(self) -> None:
        self.assertIn("line-multi-sentence", self.rules("설치합니다 3번을 봅니다"))

    def test_종결어미_뒤_마침표를_검출한다(self) -> None:
        self.assertEqual(self.rules("캐시를 껐다."), ["trailing-period"])

    def test_인용_블록_안의_마침표도_검출한다(self) -> None:
        self.assertEqual(self.rules("> 캐시를 껐다."), ["trailing-period"])


class EnumerationTest(Base):
    def test_한_문단에_몰린_열거_표시를_검출한다(self) -> None:
        self.assertIn("mechanical-parallel", self.rules("첫째, 읽는다 둘째, 저장한다"))

    def test_조사가_붙은_열거_표시도_검출한다(self) -> None:
        self.assertIn("mechanical-parallel", self.rules("첫째로 읽는다 둘째로 저장한다"))

    def test_항목마다_나누면_통과한다(self) -> None:
        self.assertEqual(self.rules("- 첫째, 읽는다\n- 둘째, 저장한다"), [])


# MARK: - 검사에서 빼는 자리
class SkipTest(Base):
    def test_코드_블록_안은_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("```text\n앞 — 뒤\n```"), [])

    def test_물결_울타리_블록도_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("~~~text\n앞 — 뒤\n~~~"), [])

    def test_백틱_네_개_블록이_끝난_뒤를_검사한다(self) -> None:
        self.assertEqual(self.rules("````markdown\n```\n안쪽\n```\n````\n\n앞 — 뒤"), ["em-dash"])

    def test_닫은_frontmatter_는_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("---\ntitle: 앞 — 뒤\n---\n\n본문입니다"), [])

    def test_닫지_않은_가로줄은_본문으로_본다(self) -> None:
        self.assertEqual(self.rules("---\n앞 — 뒤"), ["em-dash"])

    def test_줄_끝_주석은_그_줄을_건너뛴다(self) -> None:
        self.assertEqual(self.rules("앞 — 뒤 <!-- doccheck: off -->"), [])

    def test_주석만_있는_줄은_파일_전체를_끈다(self) -> None:
        self.assertEqual(self.rules("<!-- doccheck: off -->\n앞 — 뒤"), [])

    def test_규칙_이름을_적으면_그_규칙만_끈다(self) -> None:
        self.assertEqual(self.rules("<!-- doccheck: off em-dash -->\n앞 — 뒤  \n캐시를 껐다."), ["trailing-period"])

    def test_인자로_넘긴_규칙도_끈다(self) -> None:
        self.assertEqual(self.rules("앞 — 뒤", disabled={"em-dash"}), [])


# MARK: - 명령줄
class CommandLineTest(Base):
    def test_위반이_없으면_종료_코드가_0이다(self) -> None:
        path = self.write("본문입니다")
        self.assertEqual(self.run_main([str(path)])[0], 0)

    def test_error_가_있으면_종료_코드가_1이다(self) -> None:
        path = self.write("앞 — 뒤")
        self.assertEqual(self.run_main([str(path)])[0], 1)

    def test_기본값에서는_warning_만으로_1을_내지_않는다(self) -> None:
        path = self.write("## 무엇을 적나")
        self.assertEqual(self.run_main([str(path)])[0], 0)

    def test_fail_on_으로_기준을_낮춘다(self) -> None:
        path = self.write("## 무엇을 적나")
        self.assertEqual(self.run_main([str(path), "--fail-on", "warning"])[0], 1)

    def test_never_는_위반이_있어도_0이다(self) -> None:
        path = self.write("앞 — 뒤")
        self.assertEqual(self.run_main([str(path), "--fail-on", "never"])[0], 0)

    def test_없는_파일은_종료_코드_2를_낸다(self) -> None:
        code, _, err = self.run_main([str(self.dir / "없다.md")])
        self.assertEqual(code, 2)
        self.assertIn("파일이 없습니다", err)

    def test_마크다운이_아니면_종료_코드_2를_낸다(self) -> None:
        path = self.dir / "code.py"
        path.write_text("print()", encoding="utf-8")
        self.assertEqual(self.run_main([str(path)])[0], 2)

    def test_UTF8_이_아니면_종료_코드_2를_낸다(self) -> None:
        path = self.dir / "doc.md"
        path.write_bytes("한글 문서입니다".encode("euc-kr"))
        code, _, err = self.run_main([str(path)])
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)

    def test_모르는_규칙_이름은_종료_코드_2를_낸다(self) -> None:
        path = self.write("본문입니다")
        code, _, err = self.run_main([str(path), "--disable", "em_dash"])
        self.assertEqual(code, 2)
        self.assertIn("모르는 규칙", err)

    def test_json_형식으로_출력한다(self) -> None:
        path = self.write("앞 — 뒤")
        _, out, _ = self.run_main([str(path), "--format", "json", "--fail-on", "never"])
        self.assertEqual(json.loads(out)[0]["rule"], "em-dash")

    def test_규칙_목록을_출력한다(self) -> None:
        _, out, _ = self.run_main(["--list-rules"])
        self.assertEqual(len(out.strip().splitlines()), len(doccheck.CHECKS))


class FixBreaksTest(Base):
    def test_줄_끝에_공백_두_칸을_붙인다(self) -> None:
        path = self.write("첫 줄입니다\n둘째 줄입니다\n")
        self.run_main(["--fix-breaks", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), "첫 줄입니다  \n둘째 줄입니다\n")

    def test_줄_끝_표시를_그대로_둔다(self) -> None:
        path = self.dir / "crlf.md"
        path.write_bytes("첫 줄입니다\r\n둘째 줄입니다\r\n".encode("utf-8"))
        self.run_main(["--fix-breaks", str(path)])
        self.assertEqual(path.read_bytes(), "첫 줄입니다  \r\n둘째 줄입니다\r\n".encode("utf-8"))

    def test_검사를_끈_파일은_고치지_않는다(self) -> None:
        원본 = "<!-- doccheck: off -->\n첫 줄입니다\n둘째 줄입니다\n"
        path = self.write(원본)
        self.run_main(["--fix-breaks", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), 원본)

    def test_없는_파일은_종료_코드_2를_낸다(self) -> None:
        self.assertEqual(self.run_main(["--fix-breaks", str(self.dir / "없다.md")])[0], 2)


# MARK: - markdownlint 와 겹치는 형태
class EmphasisHeadingTest(Base):
    def test_굵은_글씨_한_줄_문단을_검출한다(self) -> None:
        self.assertEqual(self.rules("## 지원 범위\n\n**앱**\n\n본문입니다"), ["emphasis-heading"])

    def test_뒤에_설명이_이어지면_통과한다(self) -> None:
        self.assertEqual(self.rules("**안내 문구**: 로그인 수단을 고릅니다"), [])

    def test_문단_안의_첫_줄이면_통과한다(self) -> None:
        self.assertEqual(self.rules("**규칙을 먼저 씁니다**  \n이유는 다음 줄에 씁니다"), [])

    def test_문장부호로_끝나면_통과한다(self) -> None:
        self.assertEqual(self.rules("**입력 칸:**"), [])

    def test_인라인_코드가_섞이면_통과한다(self) -> None:
        self.assertEqual(self.rules("**`fluent-korean`이 맡는 부분이라 그대로 남습니다**"), [])

    def test_목록_항목은_검사하지_않는다(self) -> None:
        self.assertEqual(self.rules("- **앱**"), [])


class TablePipeSpacingTest(Base):
    def test_붙여_쓴_구분선을_검출한다(self) -> None:
        self.assertEqual(self.rules("| 기기 | 값 |\n|---|---|\n| iOS | 15.6 |"), ["table-pipe-spacing"])

    def test_정렬_표시가_있는_구분선도_검출한다(self) -> None:
        self.assertEqual(self.rules("| 기기 | 값 |\n|:---|---:|"), ["table-pipe-spacing"])

    def test_공백을_둔_표는_통과한다(self) -> None:
        self.assertEqual(self.rules("| 기기 | 값 |\n| --- | :---: |\n| iOS | 15.6 |"), [])

    def test_인라인_코드_안의_세로줄은_칸_경계로_보지_않는다(self) -> None:
        self.assertEqual(self.rules("| 명령 | 뜻 |\n| --- | --- |\n| `a|b` | 파이프 |"), [])


class CodeFenceLanguageTest(Base):
    def test_언어_없는_코드_블록을_검출한다(self) -> None:
        self.assertEqual(self.rules("```\ncode\n```"), ["code-fence-language"])

    def test_언어를_적으면_통과한다(self) -> None:
        self.assertEqual(self.rules("```bash\nls\n```"), [])


class FixFormatTest(Base):
    def test_굵은_글씨_줄을_앞_제목보다_한_단계_아래_제목으로_바꾼다(self) -> None:
        path = self.write("## 3. 지원 범위\n\n**앱**\n\n본문입니다\n")
        self.run_main(["--fix-format", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), "## 3. 지원 범위\n\n### 앱\n\n본문입니다\n")

    def test_표_줄의_칸_간격을_맞춘다(self) -> None:
        path = self.write("| 기기 | 값 |\n|:---|---|\n| `a|b` | 값 |\n")
        self.run_main(["--fix-format", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), "| 기기 | 값 |\n| :--- | --- |\n| `a|b` | 값 |\n")

    def test_언어_없는_코드_블록에_text_를_붙인다(self) -> None:
        path = self.write("```\ncode\n```\n")
        self.run_main(["--fix-format", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), "```text\ncode\n```\n")

    def test_fix_breaks_만_주면_다른_형태는_고치지_않는다(self) -> None:
        원본 = "|---|---|\n"
        path = self.write(원본)
        self.run_main(["--fix-breaks", str(path)])
        self.assertEqual(path.read_text(encoding="utf-8"), 원본)


# MARK: - 훅
class HookTest(Base):
    def test_마크다운이_아니면_대상에서_뺀다(self) -> None:
        self.assertIsNone(posttool.target_path({"tool_input": {"file_path": str(ROOT / "scripts/doccheck.py")}}))

    def test_없는_파일도_대상에서_뺀다(self) -> None:
        self.assertIsNone(posttool.target_path({"tool_input": {"file_path": str(self.dir / "없다.md")}}))

    def test_알림에_실행할_수_있는_절대_경로를_넣는다(self) -> None:
        path = self.write("앞 — 뒤", name="공백 있는.md")
        문구 = posttool.build_message(path, doccheck.check(path))
        self.assertIn(str(ROOT / "scripts" / "doccheck.py"), 문구)
        self.assertIn(f"'{path}'", 문구)

    def test_제목_안내는_제목_규칙에_걸릴_때만_붙인다(self) -> None:
        줄표 = self.write("앞 — 뒤", name="dash.md")
        제목 = self.write("## 무엇을 적나", name="heading.md")
        self.assertNotIn("명사구", posttool.build_message(줄표, doccheck.check(줄표)))
        self.assertIn("명사구", posttool.build_message(제목, doccheck.check(제목)))

    def test_세션_훅이_write_폴더의_지침을_모두_넣는다(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            session.main()
        지침 = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        파일들 = sorted((ROOT / "prompts" / "write").glob("*.md"))
        self.assertTrue(파일들)
        for path in 파일들:
            self.assertIn(path.read_text(encoding="utf-8").strip().splitlines()[0], 지침)


# MARK: - 분야 용어
class NativeTermTest(Base):
    def matched(self, text: str) -> list[str]:
        return [f.matched for f in doccheck.check(self.write(text)) if f.rule == "native-term"]

    def test_브랜치와_함께_쓴_따다를_검출한다(self) -> None:
        self.assertEqual(self.matched("- **지금**: `stg` 는 `dev` 에서 브랜치를 땁니다"), ["땁니다"])
        self.assertEqual(self.matched("`dev` 에서 `feature/…` 를 따고 합칩니다"), ["따고"])

    def test_브랜치가_없는_따다는_통과한다(self) -> None:
        self.assertEqual(self.matched("사과를 따고 따로 둡니다"), [])

    def test_문맥_없이_검출하는_표현(self) -> None:
        self.assertEqual(self.matched("빨리 감기로 합칩니다"), ["빨리 감기"])
        self.assertEqual(self.matched("파일 이름 끝말로 층을 정합니다"), ["끝말", "층"])

    def test_다른_낱말의_일부는_통과한다(self) -> None:
        self.assertEqual(self.matched("계층 구조와 2층 건물, 끝말잇기"), [])

    def test_빌드_문맥이_없는_묶음은_통과한다(self) -> None:
        self.assertEqual(self.matched("두 묶음을 픽셀로 비교합니다"), [])
        self.assertEqual(self.matched("빌드 묶음 설정"), ["묶음"])

    def test_git_문맥의_끌어오기와_밀어_올리기(self) -> None:
        self.assertEqual(self.matched("원격 브랜치를 끌어온 뒤 밀어 올립니다"), ["끌어온", "밀어 올립니다"])
        self.assertEqual(self.matched("자료를 끌어옵니다"), [])

    def test_인라인_코드와_인용_원문은_검사하지_않는다(self) -> None:
        self.assertEqual(self.matched("`빨리 감기` 와 「포장」"), [])

    def test_검사_제외_주석이_있으면_통과한다(self) -> None:
        self.assertEqual(self.matched("꾸러미 <!-- doccheck: off -->"), [])

    def test_문맥어가_인라인_코드에만_있어도_검출한다(self) -> None:
        self.assertEqual(self.matched("`hotfix/…` 를 따서 시험합니다"), ["따서"])

    def test_빌드_배포_문맥의_손으로를_검출한다(self) -> None:
        self.assertEqual(self.matched("### 지금 손으로 하는 빌드와 패키징"), ["손으로"])
        self.assertEqual(self.matched("종이를 손으로 접습니다"), [])

    def test_처음_준비와_배포_자리를_검출한다(self) -> None:
        self.assertEqual(self.matched("## 처음 준비"), ["처음 준비"])
        self.assertEqual(self.matched("### 플랫폼별 배포 자리(예정)"), ["배포 자리"])

    def test_줄_끝이나_쉼표_앞의_묶음은_동사의_명사형이다(self) -> None:
        self.assertEqual(self.matched("빌드가 `style.css` 한 파일로 묶음, 순서를 바꾸지 않음"), [])
        self.assertEqual(self.matched("빌드가 한 파일로 묶음"), [])
        self.assertEqual(self.matched("빌드 묶음 설정"), ["묶음"])


# MARK: - 말투
class ToneTest(Base):
    def tone_rules(self, text: str, tone: str | None = None) -> list[str]:
        return [f.matched for f in doccheck.check(self.write(text), tone=tone) if f.rule == "tone-ending"]

    def test_설정이_없으면_검사하지_않는다(self) -> None:
        self.assertEqual(self.tone_rules("브랜치를 옮긴다"), [])

    def test_가장_가까운_설정_파일을_읽는다(self) -> None:
        (self.dir / ".doccheck.json").write_text('{"tone": "noun"}', encoding="utf-8")
        self.assertEqual(self.tone_rules("브랜치를 옮긴다"), ["옮긴다"])
        sub = self.dir / "docs"
        sub.mkdir()
        (sub / ".doccheck.json").write_text('{"tone": "formal"}', encoding="utf-8")
        path = sub / "doc.md"
        path.write_text("브랜치를 옮긴다", encoding="utf-8")
        self.assertEqual([f.message for f in doccheck.check(path) if f.rule == "tone-ending"],
                         ["문서 말투(「~합니다」)와 다른 끝맺음입니다"])

    def test_깨진_설정_파일은_없는_것으로_본다(self) -> None:
        (self.dir / ".doccheck.json").write_text("{tone", encoding="utf-8")
        self.assertEqual(self.tone_rules("브랜치를 옮긴다"), [])

    def test_개조식에서_임만_붙인_끝을_검출한다(self) -> None:
        self.assertEqual(self.tone_rules("그 둘이 생긴 뒤의 규칙임", "noun"), ["규칙임"])
        self.assertEqual(self.tone_rules("`prod` 로 옮기는 일이 운영 배포의 승인임", "noun"), ["승인임"])
        self.assertEqual(self.tone_rules("- 늦게 온 응답이면 `null` 임", "noun"), ["임"])

    def test_개조식에서_서술형_끝을_검출한다(self) -> None:
        self.assertEqual(self.tone_rules("브랜치를 옮긴다, 검사를 돌립니다", "noun"), ["옮긴다", "돌립니다"])
        self.assertEqual(self.tone_rules("설정 파일이 있다", "noun"), ["있다"])

    def test_개조식의_동작_끝과_명사_끝은_통과한다(self) -> None:
        본문 = "\n".join([
            "- fast-forward 로만 옮김, 순서를 바꾸지 않음",
            "- 주석을 붙임, 이름을 줄임",
            "- `prod` 로 옮기기 = 운영 배포 승인",
            "- 빌드 변형별 패키지 이름: `dev`, `prod`",
            "- 저장된 게임",
        ])
        self.assertEqual(self.tone_rules(본문, "noun"), [])

    def test_한다체에서_다른_끝을_검출한다(self) -> None:
        self.assertEqual(self.tone_rules("브랜치를 옮깁니다\n검사를 실행함\n규칙임", "plain"),
                         ["옮깁니다", "실행함", "규칙임"])
        self.assertEqual(self.tone_rules("브랜치를 옮긴다, 다음 절", "plain"), [])

    def test_합쇼체에서_다른_끝을_검출한다(self) -> None:
        self.assertEqual(self.tone_rules("브랜치를 옮긴다\n검사를 실행했음", "formal"), ["옮긴다", "실행했음"])
        self.assertEqual(self.tone_rules("브랜치를 옮깁니다", "formal"), [])

    def test_제목_표_인용은_검사하지_않는다(self) -> None:
        self.assertEqual(self.tone_rules("## 문서 말투\n| 칸 | 옮긴다 |\n「옮긴다」", "noun"), [])

    def test_명령줄에서_말투를_준다(self) -> None:
        path = self.write("브랜치를 옮긴다")
        code, out, _ = self.run_main([str(path), "--tone", "noun", "--fail-on", "warning"])
        self.assertEqual(code, 1)
        self.assertIn("tone-ending", out)


# MARK: - 결정 기록 꼴
class DecisionRecordTest(Base):
    def found(self, text: str) -> list[int]:
        return [f.line for f in doccheck.check(self.write(text)) if f.rule == "decision-record"]

    def test_결정_기록_꼴_제목을_검출한다(self) -> None:
        self.assertEqual(self.found("### 정한 것"), [1])
        self.assertEqual(self.found("## 2. 결정한 사항"), [1])
        self.assertEqual(self.found("## 결정 사항"), [1])

    def test_대상_이름_제목은_통과한다(self) -> None:
        self.assertEqual(self.found("### 배포 방식\n## 정하지 않은 값"), [])

    def test_날짜와_정했다가_함께_있는_문장을_검출한다(self) -> None:
        self.assertEqual(self.found("2026-12-08 에 아래 셋을 정했고, 근거는 노트에 있음"), [1])
        self.assertEqual(self.found("2026년 12월 8일 회의에서 결정함"), [1])

    def test_날짜나_결정_하나만_있으면_통과한다(self) -> None:
        self.assertEqual(self.found("근거와 다른 선택지: `docs/notes/2026-12-08-tv.md` 4절"), [])
        self.assertEqual(self.found("배포 방식은 팀이 정했다"), [])
        self.assertEqual(self.found("2026-12-08 에 배포함"), [])


# MARK: - 이 레포의 문서
class RepoDocsTest(Base):
    def test_레포_문서가_규칙을_지킨다(self) -> None:
        문서들 = [ROOT / "README.md", ROOT / "skills/doc-check/SKILL.md"]
        문서들 += sorted((ROOT / "prompts").rglob("*.md"))
        for path in 문서들:
            with self.subTest(문서=path.name):
                self.assertEqual(doccheck.check(path), [])


if __name__ == "__main__":
    unittest.main()
