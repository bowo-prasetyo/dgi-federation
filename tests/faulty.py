"""Nodes that misbehave or stop on purpose, for the tests: the application of :mod:`dgi.cometbft.app` with two more habits, and
a network whose nodes run it. A released node has neither (ADR 0020 §3.1 item 5).

Each node reads two files in its application's home. ``byzantine.json``, at each proposal: ``{"drop": [op_id, ...], "forced_too":
bool}`` leaves those operations out, even forced ones if ``forced_too``; ``{"insert": [tx, ...]}`` adds those to the end, though
CheckTx would refuse them. ``crash.json``, ``{"point": ..., "height": h}``, kills the process at a point of block h (ADR 0007
§10.8 item 3): ``finalize`` (during ``FinalizeBlock``), ``before_commit`` (between it and ``Commit``), ``commit_write`` (during the
write at ``Commit``) or ``committed`` (after it)."""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dgi.cometbft.app import AbciApplication, _op_id, main
from dgi.cometbft.net import LocalNet
from dgi.consensus import ReportsError

BYZANTINE, CRASH = "byzantine.json", "crash.json"


class FaultyApplication(AbciApplication):
    _crash: str | None = None
    _crash_on_change: str | None = None
    _linger = 0.0

    def _read(self, name: str) -> dict[str, Any]:
        path = self.home / name
        return json.loads(path.read_text()) if path.exists() else {}

    def _fault(self, point: str) -> None:
        if point == self._crash:
            self.log("crash", point=point)
            time.sleep(self._linger)  # CometBFT goes on passing its votes to the others meanwhile
            os._exit(137)  # as SIGKILL would: nothing more is written

    def finalize_block(self, req: Any) -> Any:
        plan = self._read(CRASH)
        self._crash = plan["point"] if plan.get("height") == req.finalize_block.height else None
        self._crash_on_change = plan["point"] if plan and plan["height"] is None else None
        self._linger = plan.get("linger", 0.0)
        out = super().finalize_block(req)
        if out.finalize_block.validator_updates:
            self._crash = self._crash or self._crash_on_change
        return out

    def _proposed(self, txs: list[str], reports: dict[str, Any] | None, height: int) -> list[str]:
        plan, chosen = self._read(BYZANTINE), list(txs)
        if plan.get("drop"):
            forced = set()
            if reports is not None and not plan.get("forced_too"):
                try:
                    forced = {op_id for _, _, op_id in self.app.forced(reports, height, reports.get("round", 0))}
                except ReportsError:
                    pass
            drop = set(plan["drop"]) - forced
            chosen = [tx for tx in chosen if _op_id(tx) not in drop]
        # Operations no honest validator would admit (ADR 0007 §9 item 4).
        return chosen + [tx for tx in plan.get("insert", []) if tx not in chosen]


@dataclass
class FaultyNet(LocalNet):
    app_command: tuple[str, ...] = (sys.executable, str(Path(__file__).resolve()))

    def byzantine(self, i: int, drop: list[str], *, forced_too: bool = False) -> None:
        """Validator ``i`` leaves the operations ``drop`` (op_ids) out of its proposals; forced ones
        too if ``forced_too``. An empty list makes it honest again."""
        path = self.nodes[i].app_home / BYZANTINE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"drop": drop, "forced_too": forced_too}))

    def insert(self, i: int, txs: list[str]) -> None:
        """Validator ``i`` adds ``txs`` to the end of each of its proposals, whatever CheckTx says.
        An empty list makes it honest again."""
        path = self.nodes[i].app_home / BYZANTINE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"insert": txs}))

    def crash(self, i: int, point: str, height: int | None, linger: float = 0.0) -> None:
        """Validator ``i``'s application kills itself at ``point`` of block ``height`` (§10.8 item 3), ``linger`` seconds
        after it: so that the others get its votes for that block, and a whole network stops at one height.
        Without a height: at the first block that changes the validators."""
        path = self.nodes[i].app_home / CRASH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"point": point, "height": height, "linger": linger}))


if __name__ == "__main__":
    main(application=FaultyApplication)
