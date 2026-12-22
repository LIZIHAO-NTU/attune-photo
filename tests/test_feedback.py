"""反馈：诊断信息不能带出路径、文件名和名字。"""
from attune import feedback
from test_api import _import, _server


def test_info_has_no_private_details():
    feedback.RECENT.clear()
    with _server() as (request, root):
        pid = _import(request, root)
        secret = str(root / "我的秘密照片.jpg")
        try:
            open(secret)
        except OSError as e:
            feedback.note(e, "test")
        request("/look/999999999", status=500)
        info = request("/api/feedback")["info"]
    assert "Attune Photo" in info and "FileNotFoundError" in info and "TypeError @ catalog.py:" in info
    assert "GB RAM" in info and "photos: " in info and "formats: .jpg" in info and "ai denoise: no" in info
    for private in (str(root), root.name, "秘密", "测试", pid, "photo0"):
        assert private not in info


def test_errors_in_our_code_are_located():
    feedback.RECENT.clear()
    try:
        feedback.info(None, "zh")
    except AttributeError as e:
        feedback.note(e)
    assert "AttributeError @ feedback.py:" in feedback.RECENT[-1] and feedback.RECENT[-1].endswith(" info")
