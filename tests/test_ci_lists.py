"""CI runs every test that needs a CometBFT binary (ADR 0009 §9 item 36).

Such a test skips itself where ``DGI_COMETBFT_BIN`` is unset, so the ordinary test matrix skips it,
and only the CometBFT job, which lists its test files by name, runs it. A file left out of that list
would never run in CI, and nothing would say so: this test does.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _needs_binary(path: Path) -> bool:
    return re.search(r"DGI_COMETBFT_(ATTACK_)?BIN", path.read_text()) is not None


def test_the_cometbft_job_runs_every_test_that_needs_the_binary():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    listed = set(re.findall(r"tests/(test_\w+\.py)", ci))
    needing = {p.name for p in (ROOT / "tests").glob("test_*.py") if p.name != Path(__file__).name and _needs_binary(p)}
    assert needing, "no test names the CometBFT binary: this check would check nothing"
    assert not needing - listed, f"not run by the CometBFT job in ci.yml: {sorted(needing - listed)}"
