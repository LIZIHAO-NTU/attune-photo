from unittest.mock import patch

from attune.cli import main


def test_cli_serve_returns_and_propagates_interrupt(tmp):
    args = ["--data", str(tmp), "serve", "--profile", "测试", "--port", "9876"]
    with patch("attune.server.serve") as serve:
        assert main(args) is None
        cfg, profile, port = serve.call_args.args
        assert cfg.data == tmp and profile == "测试" and port == 9876

    with patch("attune.server.serve", side_effect=KeyboardInterrupt):
        try:
            main(args)
        except KeyboardInterrupt:
            pass
        else:
            assert False, "服务中断应原样传出"
