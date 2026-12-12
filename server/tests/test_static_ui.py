"""Tests for serving the web UI, built or not."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.responses import FileResponse

from ledcontrolserver import main


def _serve(path: str):
    return asyncio.run(main.serve_spa(path))


def test_explains_when_ui_not_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path / "static")
    response = _serve("")
    assert response.status_code == 503
    assert b"--build-ui" in response.body


def test_serves_built_ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html></html>")
    (static / "assets" / "app.js").write_text("// js")
    (tmp_path / "secret.txt").write_text("not for serving")
    monkeypatch.setattr(main, "STATIC_DIR", static)

    def served(path: str) -> Path:
        response = _serve(path)
        assert isinstance(response, FileResponse)
        return Path(response.path)

    assert served("assets/app.js").name == "app.js"
    assert served("").name == "index.html"
    assert served("schedule").name == "index.html"          # a UI route, not a file
    assert served("../secret.txt").name == "index.html"     # nothing outside static/
