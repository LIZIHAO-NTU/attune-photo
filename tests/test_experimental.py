"""实验功能开关：默认关；beta 版能打开；正式版打不开、也不显示开关。"""
from unittest.mock import patch

import attune
from test_api import _server


def test_experimental_is_off_by_default_and_blocked_in_release():
    with _server() as (request, root):
        info = request("/api/profile")
        assert info["channel"] == attune.CHANNEL
        assert not info["settings"].get("experimental")
        assert request("/api/settings", {"experimental": True})["experimental"] is True
        assert request("/api/profile")["settings"]["experimental"] is True
        assert request("/api/settings", {"experimental": False})["experimental"] is False
        with patch.object(attune, "CHANNEL", "release"):
            assert request("/api/settings", {"experimental": True})["experimental"] is False
            assert request("/api/profile")["channel"] == "release"