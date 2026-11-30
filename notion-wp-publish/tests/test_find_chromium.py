"""맥 개인 컴퓨터에서 롱폼 썸네일 루틴이 Playwright 가 받아 둔 크롬을 찾는지."""

import os
import stat
from pathlib import Path

from notionwp import thumbnail


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_mac_playwright_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMIUM_PATH", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    exe = _exe(
        tmp_path / "Library/Caches/ms-playwright/chromium-1181/chrome-mac-arm64"
        / "Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
    )
    assert thumbnail.find_chromium() == str(exe)


def test_cloud_path_still_first(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMIUM_PATH", raising=False)
    cloud = tmp_path / "pw"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cloud))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    exe = _exe(cloud / "chromium-1100/chrome-linux/chrome")
    _exe(tmp_path / "home/Library/Caches/ms-playwright/chromium-1/chrome-mac/Chromium.app/Contents/MacOS/Chromium")
    assert thumbnail.find_chromium() == str(exe)


def test_env_override(monkeypatch):
    monkeypatch.setenv("CHROMIUM_PATH", "/x/chrome")
    assert thumbnail.find_chromium() == "/x/chrome"
