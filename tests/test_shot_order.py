"""相机的文件名从 9999 数回 0001 时，编号的先后不是拍摄的先后：导出页和导出的序号都要按拍摄时间。"""
from test_retest import _album, _api
from test_retest2 import _end


def test_export_follows_shooting_time():
    with _album() as (app, pid, ids, _):
        # 编号最大的那张最先拍
        times = {ids[2]: "2026-11-30 10:00:00", ids[0]: "2026-12-05 09:00:00", ids[1]: "2026-12-05 10:00:00"}
        with app.cat.lock:
            for i, when in times.items():
                app.cat.db.execute("UPDATE shots SET shot_time=? WHERE id=?", (when, i))
            app.cat.db.commit()
        want = [ids[2], ids[0], ids[1]]
        app.projects.update(pid, lambda rec: rec.update(shots=want, selected=sorted(ids)))
        assert app.project_view(pid)["selected"] == want
        st = _end(app.get_job(app.start_export(pid, str(app._dl), False, naming="seq")))
        assert st["saved"] == 3, st
        assert [e["shots"] for e in app.profile.read_events() if e["kind"] == "export"][-1] == want