from pathlib import Path

import pytest

from archivist.config import ROOT, Settings
from archivist.knowledge import KnowledgeBase
from archivist.permissions import Actor
from archivist.server import build_server

KB_DIR = ROOT / "data" / "kb"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def kb(state_dir: Path) -> KnowledgeBase:
    return KnowledgeBase(KB_DIR, state_dir)


@pytest.fixture
def agent() -> Actor:
    return Actor("ai-agent", "contributor")


@pytest.fixture
def reviewer() -> Actor:
    return Actor("mei", "reviewer")


@pytest.fixture
def make_server(state_dir: Path):
    """Build a server for a role. Servers built from one test share a state folder, like two
    processes (an agent and a human reviewer) pointed at the same knowledge base."""

    def make(role: str = "contributor", actor: str = "ai-agent"):
        return build_server(Settings(kb_dir=KB_DIR, state_dir=state_dir, role=role, actor=actor))

    return make
