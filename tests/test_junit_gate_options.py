"""``scripts/junit_gate.py``'s ``--fail-on-skip`` and ``--min-tests``, driven through ``main`` with synthetic JUnit reports.

The slow lane's ``real-linker`` job gates on them: a skipped test, or a selection smaller than expected, must fail the job.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "junit_gate.py"
_spec = importlib.util.spec_from_file_location("junit_gate", SCRIPT)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _report(tmp_path: Path, passed: int, skipped: tuple[tuple[str, str], ...] = (), failed: int = 0) -> str:
    cases = [f'<testcase classname="t.mod" name="test_ok{i}"/>' for i in range(passed)]
    cases += [f'<testcase classname="t.mod" name="{name}"><skipped message="{why}"/></testcase>' for name, why in skipped]
    cases += [f'<testcase classname="t.mod" name="test_bad{i}"><failure message="boom"/></testcase>' for i in range(failed)]
    path = tmp_path / "report.xml"
    path.write_text(f'<testsuites><testsuite tests="{len(cases)}" failures="{failed}" errors="0" skipped="{len(skipped)}">'
                    + "".join(cases) + "</testsuite></testsuites>")
    return str(path)


def _run(report: str, *options: str) -> int:
    return gate.main(["junit_gate.py", report, *options])


def test_a_clean_report_passes_with_both_options(tmp_path, capsys):
    assert _run(_report(tmp_path, 7), "--fail-on-skip", "--min-tests", "7") == 0


def test_a_skip_fails_under_fail_on_skip_naming_the_test_and_the_reason(tmp_path, capsys):
    report = _report(tmp_path, 6, (("test_needs_weights", "the ctc weights are not on this host"),))
    assert _run(report, "--fail-on-skip") == 1
    out = capsys.readouterr().out
    assert "t.mod::test_needs_weights: the ctc weights are not on this host" in out
    assert _run(report) == 0, "without the option a skip is tolerated, as in the other jobs"


def test_fewer_tests_than_min_tests_fails(tmp_path, capsys):
    report = _report(tmp_path, 6)
    assert _run(report, "--min-tests", "7") == 1
    assert "only 6 tests ran" in capsys.readouterr().out
    assert _run(report, "--min-tests", "6") == 0


def test_a_failure_still_fails_with_the_options(tmp_path):
    assert _run(_report(tmp_path, 7, failed=1), "--fail-on-skip", "--min-tests", "7") == 1


def test_a_missing_report_fails(tmp_path, capsys):
    assert _run(str(tmp_path / "absent.xml"), "--fail-on-skip", "--min-tests", "7") == 1
    assert "No pytest report written" in capsys.readouterr().out


def test_min_tests_without_a_value_is_a_usage_error_not_an_index_error(tmp_path, capsys):
    report = _report(tmp_path, 3)
    assert _run(report, "--min-tests") == 2
    assert "usage:" in capsys.readouterr().out
    assert _run(report, "--min-tests", "many") == 2
