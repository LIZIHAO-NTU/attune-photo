"""AI 模型的下载、删除和换位置。全部用几个字节的假模型，不联网。"""
import contextlib
import hashlib
import json
import shutil
import time
from pathlib import Path
from unittest.mock import patch

from attune import ai_denoise, download, models, people, vision_model
from test_api import _server, _wait

MODS = dict(cull=vision_model, people=people, denoise=ai_denoise)


@contextlib.contextmanager
def _fake(bad=()):
    """每个模型换成几个字节；bad 里的下载到的内容不对。"""
    body = {m.URL: k.encode() * 9 for k, m in MODS.items()}
    with contextlib.ExitStack() as st:
        for k, m in MODS.items():
            data = body[m.URL]
            st.enter_context(patch.object(m, "SIZE", len(data)))
            st.enter_context(patch.object(m, "SHA256", hashlib.sha256(data).hexdigest()))
            if k in bad:
                body[m.URL] = b"x" * len(data)
        st.enter_context(patch.object(download, "_urlopen", lambda url: iter([body[url]])))
        yield


def _items(st):
    return {i["key"]: (i["ready"], i["own"]) for i in st["items"]}


def test_download_move_and_delete():
    with _fake(), _server(with_model=False) as (request, root):
        st = request("/api/models")
        assert _items(st) == dict.fromkeys(models.KEYS, (False, False)) and st["job"] is None and st["free"] > 0
        job = _wait(request, request("/api/models/start", {"keys": ["people", "cull"]})["job"])
        assert job["items"] == dict(cull=1, people=1) and not job["failed"]
        st = request("/api/models")
        old = Path(st["dir"])
        assert _items(st) == dict(cull=(True, True), people=(True, True), denoise=(False, False))
        assert request("/api/vision")["ready"], "下载完不用重开软件"

        disk = root / "新硬盘"
        disk.mkdir()
        st = request("/api/models/dir", {"dir": str(disk)})
        new = disk / "同调模型"                                   # 不把文件直接撒在盘的根目录
        assert Path(st["dir"]) == new and _items(st)["cull"] == (True, True)
        assert sorted(p.name for p in new.iterdir()) == sorted([vision_model.FILE, people.FILE])
        assert not any(old.iterdir()), "旧的位置还占着空间"
        assert request("/api/vision")["ready"]
        models._DIRS.clear()                                      # 重开软件
        assert Path(request("/api/models")["dir"]) == new
        assert Path(request("/api/models/dir", {"dir": str(new)})["dir"]) == new     # 又选了同一个：不再套一层

        _wait(request, request("/api/models/start", {"keys": ["denoise"]})["job"])
        assert (new / ai_denoise.FILE).is_file()
        st = request("/api/models/delete", {"key": "cull"})
        assert _items(st) == dict(cull=(False, False), people=(True, True), denoise=(True, True))
        assert not request("/api/vision")["ready"] and not (new / vision_model.FILE).exists()


def test_one_failed_download_keeps_the_rest():
    with _fake(bad=["people"]), _server(with_model=False) as (request, _root):
        jid = request("/api/models/start", {"keys": list(models.KEYS)})["job"]
        for _ in range(300):
            job = request("/api/import/status?job=" + jid)
            if job["status"] != "running":
                break
            time.sleep(0.02)
        assert job["status"] == "error" and job["failed"] == ["people"]
        st = request("/api/models")
        assert _items(st) == dict(cull=(True, True), people=(False, False), denoise=(True, True))
        assert not list(Path(st["dir"]).glob("*.part"))


def test_move_failure_and_no_space_change_nothing():
    with _fake(), _server(with_model=False) as (request, root):
        _wait(request, request("/api/models/start", {"keys": ["cull", "people"]})["job"])
        before = request("/api/models")
        to = root / "满了"
        to.mkdir()
        real, n = shutil.copyfile, []

        def full(a, b):
            n.append(b)
            if len(n) == 2:
                raise OSError(28, "空间不足")
            return real(a, b)
        with patch.object(shutil, "copyfile", full):
            assert "error" in request("/api/models/dir", {"dir": str(to)})
        now = request("/api/models")
        assert now["dir"] == before["dir"] and _items(now) == _items(before)
        assert not list((to / "同调模型").iterdir())
        with patch.object(models, "_free", return_value=10):
            assert "空间" in request("/api/models/dir", {"dir": str(to)})["error"]
            assert "空间" in request("/api/models/start", {"keys": ["denoise"]})["error"]
        assert "error" in request("/api/models/dir", {"dir": "D:"}) and "error" in request("/api/models/dir", {"dir": str(root / "没有")})


def test_developer_model_is_never_deleted(tmp):
    """用 --model 指定的文件不是软件下载的：不能删，换位置也不动它。"""
    with _fake(), _server() as (request, root):
        assert _items(request("/api/models"))["cull"] == (True, False)
        request("/api/models/delete", {"key": "cull"})
        (root / "别处").mkdir()
        request("/api/models/dir", {"dir": str(root / "别处")})
        assert request("/api/vision")["ready"]


def test_unplugged_drive_and_broken_record(tmp):
    (tmp / "models.json").write_text(json.dumps({"dir": str(tmp / "拔掉的盘")}), "utf-8")
    assert models.folder(tmp) == tmp / "拔掉的盘" and not people.People(tmp).ready()
    for bad in ("{", "[]", '{"dir": 3}', '{"dir": "abc"}'):
        models._DIRS.clear()
        (tmp / "models.json").write_text(bad, "utf-8")
        assert models.folder(tmp) == tmp / "models", bad
