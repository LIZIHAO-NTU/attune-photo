"""启动本机服务时不能反查主机名：在 Mac 上可能要等很久。"""
import socket
from unittest.mock import Mock, patch

from attune.server import _Server


def test_server_starts_without_host_name_lookup():
    with patch.object(socket, "getfqdn", side_effect=AssertionError("looked up the host name")):
        with _Server(("127.0.0.1", 0), None, Mock()) as server:
            assert server.server_name == "127.0.0.1" and server.server_port > 0
