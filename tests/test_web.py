"""网页文件和本地 HTTP 服务。"""
import shutil
import subprocess
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from attune.server import make_handler


WEB = Path(__file__).resolve().parents[1] / "attune" / "web"


def _web_regression(name):
    node = shutil.which("node")
    if node is None:
        print(f"SKIP {name}（需要本机已有的 Node.js 执行网页脚本）")
        return
    script = Path(__file__).with_name("web_regressions.js")
    result = subprocess.run([node, str(script), name], capture_output=True,
                            text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "OK", result.stdout


def test_every_button_has_its_function():
    """删功能时容易漏删按钮：按钮要调用的函数必须都还在。"""
    import re
    src = "\n".join(p.read_text(encoding="utf-8") for p in WEB.glob("*.js"))
    have = set(re.findall(r"function\s+(\w+)", src)) | set(re.findall(r"(?:const|let|var|,)\s*(\w+)\s*=", src)) \
        | set(re.findall(r"window\.(\w+)\s*=", src))
    used = set(re.findall(r"""\bon[a-z]+="\s*(?:event\.\w+\(\);)?(\w+)\(""", src)) | set(re.findall(r"\brun:(\w+)\s*[,}]", src))
    assert len(used) > 50
    assert not used - have - {"if"}, sorted(used - have - {"if"})


def test_late_toggle_keeps_current_project():
    _web_regression("late_toggle_keeps_current_project")


def test_late_export_folder_after_profile_switch():
    _web_regression("late_export_folder_after_profile_switch")


def test_late_plan_save():
    _web_regression("late_plan_save")


def test_late_plan_delete():
    _web_regression("late_plan_delete")


def test_plan_delete_failure():
    _web_regression("plan_delete_failure")


def test_late_export_start_after_profile_switch():
    _web_regression("late_export_start_after_profile_switch")


def test_late_plans_after_profile_switch():
    _web_regression("late_plans_after_profile_switch")


def test_unreadable_plans_show_error():
    _web_regression("unreadable_plans_show_error")


def test_readonly_quiz_shows_error():
    _web_regression("readonly_quiz_shows_error")


def test_look_save_version_conflict():
    _web_regression("look_save_version_conflict")


def test_nine_job_does_not_follow_project():
    _web_regression("nine_job_does_not_follow_project")


def test_background_migration_leaves_new_modal_alone():
    _web_regression("background_migration_leaves_new_modal_alone")


def test_history_labels_and_jump():
    _web_regression("history_labels_and_jump")


def test_mask_hint_offers_learned_sky():
    _web_regression("mask_hint_offers_learned_sky")


def test_closed_import_stays_on_current_project():
    _web_regression("closed_import_stays_on_current_project")


def test_closed_sync_ignores_late_project_refresh():
    _web_regression("closed_sync_ignores_late_project_refresh")


def test_white_balance_cannot_change_next_photo():
    _web_regression("white_balance_cannot_change_next_photo")


def test_text_tweak_cannot_change_next_photo():
    _web_regression("text_tweak_cannot_change_next_photo")


def test_save_failure_preserves_edits_for_retry():
    _web_regression("save_failure_preserves_edits_for_retry")


def test_custom_export_size_matches_input():
    _web_regression("custom_export_size_matches_input")


def test_drop_goes_to_the_open_dialog():
    _web_regression("drop_goes_to_the_open_dialog")


def test_export_preview_carries_masks_and_heal():
    _web_regression("export_preview_carries_masks_and_heal")


def test_export_requires_an_output():
    _web_regression("export_requires_an_output")


def test_web_files():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<html lang="zh">' in html
    assert '<link rel="stylesheet" href="/web/app.css">' in html
    assert '<script src="/web/app.js"></script>' in html
    assert 'href="/web/icon.svg"' in html
    for name in ("app.css", "app.js", "masks.js", "heal.js", "icon.svg"):
        assert (WEB / name).read_bytes().strip()


def test_web_javascript_syntax():
    node = shutil.which("node")
    if node:
        result = subprocess.run([node, "--check", str(WEB / "app.js")],
                                capture_output=True, text=True, encoding="utf-8")
        assert result.returncode == 0, result.stderr


def _get(server, path):
    # 直接发送原始路径，避免客户端先把 .. 消掉。
    conn = HTTPConnection(*server.server_address, timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def test_web_http(tmp):
    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(object())) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            for path, name, mime in [
                ("/", "index.html", "text/html"),
                ("/web/index.html", "index.html", "text/html"),
                ("/web/app.css", "app.css", "text/css"),
                ("/web/app.js", "app.js", "text/javascript"),
                ("/web/icon.svg", "icon.svg", "image/svg+xml"),
            ]:
                status, headers, body = _get(server, path)
                assert status == 200, path
                assert headers["Content-Type"] == mime + "; charset=utf-8"
                assert headers["Cache-Control"] == "no-cache"
                assert body == (WEB / name).read_bytes()

            for path in ("/web/../server.py", "/web/%2e%2e/server.py", "/web/missing.js"):
                assert _get(server, path)[0] in (403, 404), path

            # 用临时文件验证每次请求都重新读取，且同类型文件也不能越界。
            web = tmp / "web"
            web.mkdir()
            (tmp / "outside.css").write_bytes(b"body {}")
            with patch("attune.server._WEB_DIR", web):
                for css in (b"body {}", b"main {}"):
                    (web / "app.css").write_bytes(css)
                    assert _get(server, "/web/app.css")[2] == css
                for path in ("/web/../outside.css", "/web/%2e%2e%2foutside.css", "/web/..%5coutside.css"):
                    assert _get(server, path)[0] in (403, 404), path
        finally:
            server.shutdown()
            thread.join()
