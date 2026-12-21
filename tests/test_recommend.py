"""推荐风格：场景判断、个人记录投票、整组套用与撤销。"""
import numpy as np

from attune import recommend as R
from attune.styles import BUILTIN
from tests.test_api import _import, _server

NAMES = {s.name for s in BUILTIN}


def _flat(rgb):
    return np.full((40, 60, 3), rgb, np.float32)


def test_scene_rules():
    assert R.scene(_flat((0.02, 0.02, 0.03)), 8) == "night"
    assert R.scene(_flat((0.2, 0.5, 0.2)), 13) == "green"
    assert R.scene(_flat((0.7, 0.45, 0.2)), 13) == "warm"
    assert R.scene(_flat((0.3, 0.5, 0.8)), 13) == "blue"
    assert R.scene(_flat((0.5, 0.5, 0.52)), 13) == "gray"
    assert R.scene(_flat((0.7, 0.45, 0.2)), 6) == "plain"      # 室内暖灯不当成夕阳


def test_usual_choices_exist_and_new_user_is_not_called_learned():
    for name, (_, usual) in R.SCENES.items():
        assert len(usual) >= 6 and set(usual) <= NAMES, name
    out = R.recommend(["night"], [], NAMES)
    assert len(out["picks"]) == 3 and out["more"] and not out["learned"]
    again = R.recommend(["night"], [], NAMES, [p["style"] for p in out["picks"]])
    assert not {p["style"] for p in out["picks"]} & {p["style"] for p in again["picks"]}


def test_personal_vote_follows_similar_photos():
    E = np.eye(4, dtype=np.float32)
    past_E = np.repeat(E[:2], 6, 0)
    past = [dict(style="黑金", strength=0.8)] * 6 + [dict(style="日系清新", strength=1.0)] * 6
    first = R.personal(E[:1], past_E, past)[0]
    assert first["style"] == "黑金" and abs(first["strength"] - 0.8) < 1e-6 and first["why"] == R.SIMILAR
    assert R.personal(E[:1], past_E[:2], past[:2]) == []       # 少于 3 次不假装懂你


def test_apply_to_group_keeps_sliders_and_can_be_undone():
    with _server() as (request, root):
        pid = _import(request, root)
        path = "/api/project?id=" + pid
        project = request(path)
        a, b = (s["id"] for s in project["items"])
        v = project["active_version"]
        mine = dict(style="本色", strength=1.0, tweak={"exposure": 0.5}, crop=dict(x=0.1, y=0.1, w=0.5, h=0.5))
        assert request("/api/look/choose", dict(project=pid, version=v, shot=a, **mine)) == {"ok": True}
        before = request(path)["edits"]
        rec = request("/api/recommend", dict(project=pid, ids=[a, b]))
        assert rec["n"] == 2 and len(rec["picks"]) == 3 and not rec["learned"]
        done = request("/api/recommend/apply", dict(project=pid, version=v, ids=[a, b], style="黑金", strength=0.7))
        edits = request(path)["edits"]
        assert {e["style"] for e in edits.values()} == {"黑金"} and len(edits) == 2
        assert edits[str(a)]["tweak"] == {"exposure": 0.5} and edits[str(a)]["crop"] == before[str(a)]["crop"]
        request("/api/recommend/restore", dict(project=pid, version=v, before=done["before"]))
        assert request(path)["edits"] == before
