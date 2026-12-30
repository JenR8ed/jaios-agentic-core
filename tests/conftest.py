"""Shared pytest fixtures and test seams (U-3 clock, U-7 socket blocker)."""

from __future__ import annotations

import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest


class FakeClock:
    """Deterministic injectable clock seam (U-3) for wall-clock and expiry tests."""

    def __init__(
        self,
        *,
        start_utc: datetime | None = None,
        start_mono: float = 1000.0,
    ) -> None:
        self._utc = start_utc or datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)
        self._mono = start_mono

    def utc_now(self) -> datetime:
        return self._utc

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        self._mono += seconds
        self._utc += timedelta(seconds=seconds)


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """U-7 socket-blocking fixture: fails loudly on any outbound network attempt."""

    def _deny_network(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Outbound network access is forbidden in M0.1 mock/CI tests")

    monkeypatch.setattr(socket, "socket", _deny_network)
    monkeypatch.setattr(socket, "create_connection", _deny_network)


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    """Deterministic read-only sample workspace for integration and tool tests."""
    repo = tmp_path / "sample_repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / "README.md").write_text(
        "# Sample Repo\n\nDeterministic demo workspace.\n", encoding="utf-8"
    )
    (repo / "docs" / "README.md").write_text("# Docs Index\n\nOverview.\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text('"""Demo module."""\nVALUE = 42\n', encoding="utf-8")
    (repo / ".env.example").write_text("APP_MODE=local\n", encoding="utf-8")
    (repo / ".env.sample").write_text("APP_MODE=local\n", encoding="utf-8")
    (repo / ".env.template").write_text("APP_MODE=local\n", encoding="utf-8")
    return repo
