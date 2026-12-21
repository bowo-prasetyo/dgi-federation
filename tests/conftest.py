from __future__ import annotations

import os
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent

# Every block of every test checks its incremental app hash against a full hash of the state
# (ADR 0007 §11.6 item 5, dgi.orderer.StateHasher).
os.environ.setdefault("DGI_CHECK_APP_HASH", "1")
# Every operation applied in every test is validated again at once and must be refused by the
# one-time key it used up (ADR 0007 Amendment 13, dgi.registry.ONE_TIME_KEYS).
os.environ.setdefault("DGI_CHECK_REPLAY", "1")


@pytest.fixture(scope="session")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")


@pytest.fixture(scope="session")
def task_map(tasks):
    return {t.task_id: t for t in tasks}


@pytest.fixture
def mock_config():
    return load_config(ROOT / "configs" / "genesis-mock.toml")


@pytest.fixture
def fed(mock_config, tasks):
    return build_federation(mock_config, tasks)
