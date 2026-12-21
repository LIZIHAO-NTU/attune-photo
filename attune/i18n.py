"""全局语言保存在数据目录。请求和后台任务各自保留启动时的语言。"""
import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

LANGUAGES = {"zh": "中文", "en": "English"}
language = ContextVar("language", default="zh")
_lock = Lock()


def read_language(data):
    try:
        with _lock:
            value = json.loads((Path(data) / "language.json").read_text("utf-8"))
        if isinstance(value, dict) and value.get("language") in LANGUAGES:
            return value["language"]
    except (OSError, ValueError, TypeError):
        pass
    return None


def save_language(data, lang):
    if not isinstance(lang, str) or lang not in LANGUAGES:
        raise ValueError(t("不支持这个界面语言"))
    with _lock:
        temp = NamedTemporaryFile(dir=data, delete=False)
        path = Path(temp.name)
        try:
            with temp:
                temp.write(json.dumps({"language": lang}).encode())
            path.replace(Path(data) / "language.json")
        finally:
            path.unlink(missing_ok=True)


def first_run(data):
    if read_language(data) or any((data / "projects").glob("*.json")):
        return False
    for path in (data / "profiles").glob("*/settings.json"):
        try:
            if json.loads(path.read_text("utf-8")).get("experience"):
                return False
        except (OSError, ValueError, AttributeError):
            continue
    return True


@lru_cache
def translations(lang):
    if lang in LANGUAGES and lang != "zh":
        try:
            path = Path(__file__).parent / "web" / "i18n" / (lang + ".json")
            table = json.loads(path.read_text("utf-8"))
            if isinstance(table, dict):
                return table
        except (OSError, ValueError):
            pass
    return {}


def source(key, **values):
    """数据标识、旧项目的理由和静态表保留中文，显示时再翻译。"""
    return re.sub(r"{(\w+)}", lambda m: str(values.get(m[1], m[0])), key) if values else key


def t(key, *, lang=None, **values):
    text = translations(lang or language.get()).get(key, key)
    # 一个句子里可能有几个数量，各自决定单复数。
    text = re.sub(r"\[s:(\w+)\]", lambda m: "" if values.get(m[1]) == 1 else "s", text)
    return source(text, **values)


def month_name(number):
    if language.get() == "en":
        return "January February March April May June July August September October November December".split()[number - 1]
    return number
