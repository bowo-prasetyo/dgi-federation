"""CI runs every test that needs a CometBFT binary (ADR 0009 §9 item 36), and every test unless only documents
change.

Such a test skips itself where ``DGI_COMETBFT_BIN`` is unset, so the ordinary test matrix skips it,
and only the CometBFT job, which lists its test files by name, runs it. A file left out of that list
would never run in CI, and nothing would say so: this test does.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _needs_binary(path: Path) -> bool:
    return re.search(r"DGI_COMETBFT_(ATTACK_)?BIN", path.read_text()) is not None


def test_the_cometbft_job_runs_every_test_that_needs_the_binary():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    listed = set(re.findall(r"tests/(test_\w+\.py)", ci))
    needing = {p.name for p in (ROOT / "tests").glob("test_*.py") if p.name != Path(__file__).name and _needs_binary(p)}
    assert needing, "no test names the CometBFT binary: this check would check nothing"
    assert not needing - listed, f"not run by the CometBFT job in ci.yml: {sorted(needing - listed)}"


def test_no_file_is_in_both_parts_of_the_cometbft_job():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    files = re.findall(r"tests/test_\w+\.py", ci.split("part:", 1)[1].split("steps:", 1)[0])
    assert files and len(files) == len(set(files))


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("paths, tested", [
    (["README.md"], False), (["docs/decisions/0014-operator-dependencies.md", "README.md"], False),
    (["docs/a b é.md"], False), (["docs/join/4-member.md"], True), (["README.md", "docs/join/README.md"], True),
    (["SECURITY.md", "CONTRIBUTING.md"], False), (["docs/joins.md"], False), (["docs/trial/recovery.md"], True), (["docs/trials.md"], False), ([], True), (["docs/x.md", "src/dgi/cli.py"], True), (["src/dgi/cli.py", "docs/x.md"], True),
    (["docs/x.py"], True), (["docs/schema.json"], True), (["benchmarks/README.md"], True), (["src/docs/x.md"], True),
    (["tests/test_ci_lists.py"], True), ([".github/workflows/ci.yml"], True), (["pyproject.toml"], True)])
def test_only_a_change_of_documents_alone_goes_untested(paths, tested):
    out = subprocess.run(["bash", str(ROOT / ".github" / "scripts" / "needs-tests.sh")], text=True, capture_output=True,
                         input="".join(f"{p}\n" for p in paths), check=True)
    assert out.stdout == ("true\n" if tested else "false\n")


def test_no_code_reads_a_document():
    """Else a change to that document would need the tests, as one of the guide for joining or of the trial's plan does, whose commands tests run."""
    reads = re.compile(r"""/ ["'](docs(?!["'] / ["'](?:join|trial)["'])|README)|(open|Path|read_text|joinpath)\(["'](docs/(?!(?:join|trial)/)|README)""")
    code = [p for d in ("src", "tests", ".github") for p in (ROOT / d).rglob("*") if p.suffix in (".py", ".sh", ".yml")]
    assert [str(p) for p in code if p.name != Path(__file__).name and reads.search(p.read_text())] == []
