"""检查更新：只在点了以后问 GitHub；只提示本系统能用的新版本。全部用假数据，不联网。"""
import json
import sys
from pathlib import Path
from unittest.mock import patch

from attune import feedback, update
from test_api import _server

ROOT = Path(__file__).resolve().parents[1]
BODY = """<!-- zh
- 第一条「自动」
-->

**Beta.** Intro

### Changed

- Click **Auto** in [settings](https://example.com) `now`
- <img src=x onerror=alert(1)>

### Install

1. Run it
- not a change
"""


def _release(tag, *names, **kw):
    return dict(tag_name=tag, assets=[dict(name=n) for n in names], body=BODY, **kw)


LIST = [_release("v0.10.0-mac1", "a.dmg"), _release("v0.10.0", "a-setup.exe"),
        _release("v0.9.0-mac2", "a.dmg"), _release("v0.9.0-mac1", "a.dmg"), _release("v0.9.0", "a-setup.exe"),
        _release("v9.0.0", "a-setup.exe", draft=True), _release("v8.0.0"), _release("models-1", "m.onnx"),
        _release("v7.0.0/../../x", "a-setup.exe"), _release("v0.2.2", "a-setup.exe"), _release("v0.1.0", "a-setup.exe")]


def _check(platform, language="en", version="0.2.2", data=LIST):
    with patch.object(sys, "platform", platform), patch.object(update, "__version__", version):
        return update.check(language, lambda url: json.dumps(data).encode())


def test_newer_versions_for_this_system():
    r = _check("win32")
    assert r["current"] == "0.2.2" and [x["version"] for x in r["newer"]] == ["0.10.0", "0.9.0"]   # 按数字比，不按文字比
    assert r["newer"][0]["url"].endswith("/attune-photo/releases/tag/v0.10.0")
    mac = _check("darwin")["newer"]
    assert [x["url"].rsplit("/", 1)[1] for x in mac] == ["v0.10.0-mac1", "v0.9.0-mac2"]
    assert mac[0]["notes"] == r["newer"][0]["notes"]       # Mac 那条没有更新内容，用同版本 Windows 的
    for version in ("0.10.0", "1.0.0"):
        assert _check("win32", version=version)["newer"] == []
    assert _check("darwin", data=[_release("v0.3.0", "a-setup.exe")])["newer"] == []   # 只出了 Windows 版，不提示 Mac


def test_notes_keep_only_changes():
    assert update.notes(BODY) == ["Click Auto in settings now", "<img src=x onerror=alert(1)>"]
    assert update.notes(BODY, "zh") == ["第一条「自动」"]
    assert update.notes("### Changed\r\n\r\n- One\r\n", "zh") == ["One"]      # 没写中文就显示英文
    assert update.notes(None) == []


def test_release_notes_have_both_languages():
    """下一版的发布说明也要能在软件里显示中英文。"""
    body = (ROOT / "packaging/release-notes.md").read_text("utf-8")
    zh, en = update.notes(body, "zh"), update.notes(body)
    assert zh and len(zh) == len(en)
    assert not any("\u4e00" <= c <= "\u9fff" for x in en for c in x)


def test_only_asks_when_clicked():
    calls = []

    def fetch(url):
        calls.append(url)
        return json.dumps(LIST).encode()

    with _server() as (request, root), patch.object(update, "_fetch", fetch):
        info = request("/api/profile")
        assert info["version"] == update.__version__ and info["github"] == feedback.GITHUB
        request("/api/projects")
        assert calls == []
        with patch.object(sys, "platform", "win32"):
            assert request("/api/update/check", {})["newer"][0]["version"] == "0.10.0"
        assert calls == [update.API]
        with patch.object(update, "_fetch", side_effect=OSError("offline")):
            assert request("/api/update/check", {}) == {"error": "OSError"}
        with patch.object(update, "_fetch", return_value=b"<html>blocked"):
            assert "error" in request("/api/update/check", {})
