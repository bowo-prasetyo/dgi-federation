from __future__ import annotations

from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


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
