"""中英文共用模板，只有展示文字能被翻译。"""
import ast
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from unittest.mock import patch

from attune import i18n, projects, tweak
from attune.nine import captions
from test_api import _import, _server, _wait


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "attune/web"
JS = (WEB / "app.js").read_text("utf-8") + (WEB / "masks.js").read_text("utf-8") + "\n" + (WEB / "heal.js").read_text("utf-8")
EN = json.loads((WEB / "i18n/en.json").read_text("utf-8"))
CALL = re.compile(r'\bt\(("(?:[^"\\]|\\.)*")')
HAN = re.compile("[一-鿿]+")


def _python_files():
    for path in [*sorted((ROOT / "attune").glob("*.py")), ROOT / "packaging/windows/launcher.py"]:
        yield path.stem, ast.parse(path.read_text("utf-8"))


def _keys(tree):
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("t", "source", "desktop_text") and node.args
                and isinstance(node.args[0], ast.Constant)):
            yield node.args[0]


def test_translation_keys():
    keys = {json.loads(k) for k in CALL.findall(JS)}
    for _, tree in _python_files():
        keys.update(k.value for k in _keys(tree))
    assert keys == EN.keys(), keys ^ EN.keys()
    for key, value in EN.items():
        assert value.strip() and not HAN.search(value), key
        variables = re.findall(r"{(\w+)}", key)
        assert sorted(variables) == sorted(re.findall(r"{(\w+)}", value)), key
        assert set(re.findall(r"\[s:(\w+)\]", value)) <= set(variables), key


# 扫描时只排除确实不应该翻译的存储值、匹配词和纯中文日期分支。
_EXCEPTIONS = {
    "benshe_learn": "相机直出 本色 本色+你的偏好 夜景 白天 全局偏好 按画面 近似· 真实渲染· 近似·按画面 近似·本色 近似·现在的偏好 真实渲染更接近比例",
    "color_learn": "本色", "compose": "居中 左三分 右三分 上三分 下三分 原图",
    "exporter": "本色", "geometry": "原比例 自由", "i18n": "中文",
    "importer": "导入:", "intent": "本色", "migrate": "迁移: 迁移成片: 真实渲染更接近比例",
    "nine": "本色 一二三四五六七八九十 月 十 暗调 明亮 暖 冷",
    "prefs": "默认", "projects": "年 月 日 日–", "reference": "参考图风格", "recommend": "本色 霓虹夜色 黑金 港风 暗调 冷峻 黑白 日系清新 浓郁风光 灰绿 胶片暖调 沉静纪实 湖光秋色 柔光 青橙电影 怀旧琥珀",
    "server": "默认 本色 完成 出错 已取消", "sharing": "本色", "versions": "本色", "styles": "倾城 梦核 暗调 柔光 湖光秋色 港风 青橙电影 霓虹夜色 黑金",
    "tweak": "太 太亮的地方 去灰 压高光 提阴影",
}


def test_python_unmarked_chinese():
    bad = []
    for name, tree in _python_files():
        if name in ("cli", "report", "evaluate"):
            continue  # 纯命令行报告
        marked = set(_keys(tree))
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                marked.add(node.value)  # 文档字符串
            if isinstance(node, ast.Assign) and name == "tweak":
                if any(getattr(x, "id", "") in ("_NEG", "_LITTLE", "_MUCH", "_SPLIT") for x in node.targets):
                    marked.update(ast.walk(node))
            if isinstance(node, ast.AnnAssign) and name == "tweak" and node.target.id == "_RULES":
                for row in node.value.elts:
                    marked.update(ast.walk(row.elts[0]))
            if isinstance(node, ast.FunctionDef) and name == "server" and node.name == "serve":
                marked.update(ast.walk(node))  # 命令行启动提示
        for node in ast.walk(tree):
            if node in marked or not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            value = node.value
            if not HAN.search(value) or value in _EXCEPTIONS.get(name, "").split():
                continue
            if name == "projects" and value.startswith(r"(\d{4})年"):
                continue                                    # 用来认出自动日期名
            if name == "catalog" and "CREATE TABLE" in value:
                continue
            if name == "benshe_learn" and value == "本色+偏好 更接近成片的比例":
                continue
            bad.append((name, node.lineno, value[:50]))
    assert not bad, bad


def test_js_unmarked_chinese():
    # 双语首屏、旧理由和说明的匹配词、原始状态、月份、折叠面板和数据标识。
    allow = set(("中文 选择界面语言 继续 完成 出错 本色 默认 技术提示 大面积过曝 一点 多一些 从 导入的 未还原 "
                 "从参考图提炼 柔和 阴影偏 高光偏 一 二 三 四 五 六 七 八 九 十 十一 十二 "
                 "明暗 白平衡与色彩 质感 锐化与降噪 效果 曲线 分色 三区着色 风格 一句话 同步 排队中").split())
    code = "\n".join(line for line in JS.splitlines() if not line.strip().startswith("//"))
    assert not set(HAN.findall(CALL.sub("", code))) - allow


def test_language_storage(tmp):
    assert i18n.first_run(tmp) and i18n.read_language(tmp) is None
    for bad in ("ru", "", None, [], 1):
        try:
            i18n.save_language(tmp, bad)
            assert False, bad
        except ValueError:
            pass
    path = tmp / "language.json"
    for corrupt in ("{", "[]", '{"language":"bad"}', '{"language":[]}'):
        path.write_text(corrupt, "utf-8")
        assert i18n.read_language(tmp) is None
    i18n.save_language(tmp, "en")
    assert not i18n.first_run(tmp)
    with patch.object(Path, "replace", side_effect=OSError):
        try:
            i18n.save_language(tmp, "zh")
            assert False
        except OSError:
            pass
    assert i18n.read_language(tmp) == "en" and list(tmp.iterdir()) == [path]
    i18n.save_language(tmp, "zh")
    assert i18n.read_language(tmp) == "zh" and not i18n.first_run(tmp)


def test_existing_user(tmp):
    assert i18n.first_run(tmp)
    projects.Projects(tmp).create([])
    assert not i18n.first_run(tmp)
    with _server() as (request, _):
        assert request("/api/language")["first"]
        request("/api/settings", {"experience": "beginner"})
        request("/api/profile/create", {"name": "另一位"})
        data = request("/api/language")
        assert not data["first"] and data["language"] == "zh"


def test_windows_language(tmp):
    from test_windows_package import launcher

    key = "同调 Attune Photo"
    with patch.object(launcher, "system_language", return_value="en"):
        assert launcher.desktop_text(key, data=tmp) == "Attune Photo"
        i18n.save_language(tmp, "zh")
        assert launcher.desktop_text(key, data=tmp) == key
    with patch.object(launcher, "system_language", return_value="zh"):
        i18n.save_language(tmp, "en")
        assert launcher.desktop_text(key, data=tmp) == "Attune Photo"


def test_english_dates():
    token = i18n.language.set("en")
    try:
        assert projects.default_name(set(), date(2026, 1, 2)) == "January 2, 2026"
        assert projects.shoot_date_name(["2026:01:02 12:00:00", "2026:01:05 12:00:00"]) == "January 2–5, 2026"
        text = captions(["2026:01:02 12:00:00"], [[50, 0, 0]], 1)
        assert not HAN.search(str(text)) and "January 2, 1 moment " in str(text)
        assert i18n.t("没有这条翻译 {n}", n="A{n}") == "没有这条翻译 A{n}"
    finally:
        i18n.language.reset(token)


def test_english_tweaks():
    ops, ok, bad = tweak.parse("a bit warmer and much brighter, more contrast, less saturated, softer, sharper")
    assert ops == dict(temp=.075, exposure=.4, contrast=.2, saturation=-.15, clarity=-.2, sharpen=.2)
    assert len(ok) == 6 and not bad
    assert tweak.parse("COOLER, darker")[0] == tweak.parse("更冷，更暗")[0]
    assert tweak.parse("slightly warmer")[0] == tweak.parse("再暖一点")[0]


def test_english_round_trip():
    with _server() as (request, root):
        request("/api/language", {"language": "fr"}, status=400)
        assert request("/api/language", {"language": "en"})["messages"] == EN
        assert request("/api/import", {"folder": str(root / "missing")}, status=400)["error"] == "Folder not found"
        request("/api/profile/create", {"name": "曝光"})
        assert request("/api/language")["language"] == "en"
        pid = _import(request, root)
        url = "/api/project?id=" + pid
        project = request(url)
        assert project["name"] == "January 2, 2026" and project["profile"] == "曝光"
        sid = project["items"][0]["id"]
        assert any(HAN.search(str(x["reasons"])) for x in project["items"])
        request("/api/toggle", dict(project=pid, id=sid, on=True))
        edit = dict(project=pid, version="v1", shot=sid, style="本色", tweak={"exposure": .1})
        assert request("/api/look/choose", edit)["ok"]
        assert request(url)["edits"][str(sid)]["style"] == "本色"
        request("/api/version/rename", dict(project=pid, id="v1", name="本色"))
        assert request(url)["versions"][0]["user_named"]
        assert not HAN.search(str(request("/api/review?project=" + pid)))
        dest = root / "export"
        job = request("/api/export", dict(project=pid, folder=str(dest), originals="all", xmp=False))
        result = _wait(request, job["job"])
        assert result["status"] == "done" and result["stage_label"] == "Done"
        assert list((dest / "Edited").glob("*.jpg"))
        for copy in (dest / "Originals").glob("*.jpg"):
            assert copy.read_bytes() == (root / "原片" / copy.name).read_bytes()
        assert list((dest / "Originals").glob("*.jpg"))
        assert request("/api/import/status?job=missing")["status"] == "error"
        request("/api/language", {"language": "zh"})
        assert request(url)["name"] == "2026年1月2日"          # 自动日期名跟着界面语言


def test_web_language_switch():
    node = shutil.which("node")
    if node:
        subprocess.run([node, str(ROOT / "tests/i18n.js")], check=True, timeout=10)


def test_english_tweak_understands_negation():
    """「less warm」「don't make it darker」要往反方向调，不能照字面加上去。"""
    from attune.tweak import parse
    cases = {"warmer": ("temp", 1), "less warm": ("temp", -1), "too warm": ("temp", -1), "not so cool": ("temp", 1),
             "don't make it darker": ("exposure", 1), "a bit brighter": ("exposure", 1),
             "less contrast": ("contrast", -1), "less saturated": ("saturation", -1), "less vibrant": ("vibrance", -1)}
    for text, (key, sign) in cases.items():
        ops = parse(text)[0]
        assert ops.get(key, 0) * sign > 0, (text, ops)
    assert not parse("don't sharpen")[0]
