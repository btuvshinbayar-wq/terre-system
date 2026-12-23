import datetime
import os
import pathlib
import shutil
import sys
from zoneinfo import ZoneInfo

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent      # програмын код (Program Files дотор байж болно)


def _user_dir():
    """Тохиргоо, өгөгдөл хадгалах газар. Суулгасан хувилбарт %APPDATA%\\TED."""
    if os.environ.get("TERRE_HOME"):
        return pathlib.Path(os.environ["TERRE_HOME"])
    if (ROOT / "installed.flag").exists() or not os.access(ROOT, os.W_OK):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return pathlib.Path(base) / "Terre System"
    return ROOT                                               # хөгжүүлэлтийн горим: кодын хавтас


HOME = _user_dir()
DATA = HOME / "data"
SECRETS = HOME / "secrets"
CONFIG_FILE = HOME / "config.yaml"
for _d in (HOME, DATA, SECRETS):
    _d.mkdir(parents=True, exist_ok=True)
if not CONFIG_FILE.exists() and (ROOT / "config.example.yaml").exists() and HOME != ROOT:
    shutil.copy(ROOT / "config.example.yaml", CONFIG_FILE)


def _load():
    path = CONFIG_FILE if CONFIG_FILE.exists() else ROOT / "config.example.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


CFG = _load()
TZ = ZoneInfo(CFG.get("timezone", "Asia/Ulaanbaatar"))
DEMO = bool(CFG.get("demo_mode"))
FROZEN = (ROOT / "installed.flag").exists()


def lang():
    """TED таньд ямар хэлээр мэдээлэл өгөх вэ (config: language). "en" = англиар (анхдагч), "mn" = монголоор.
    Тушаалыг аль ч хэлээр өгч болно. Мэйлийн хариу ноорог ирсэн мэйлийн хэлээрээ хэвээр."""
    return "mn" if str(CFG.get("language", "en")).lower().startswith("mn") else "en"


def EN():
    return lang() == "en"


def address():
    """TED таныг ингэж дуудна. Англи горимд нэргүйгээр "Sir" (config: address_en),
    монгол горимд config: address. Гарын үсэгт owner_name хэвээр."""
    if EN():
        return str(CFG.get("address_en") or "Sir").strip()
    return str(CFG.get("address") or CFG.get("owner_name") or "").strip()


def save_config_value(path_keys, value):
    """Самбараас тохиргоо өөрчлөх (жишээ нь demo_mode). Тайлбаруудыг хадгалахын тулд мөрөөр нь засна."""
    text = CONFIG_FILE.read_text(encoding="utf-8") if CONFIG_FILE.exists() else ""
    key = path_keys[-1]
    import re
    pat = re.compile(rf"^(\s*{re.escape(key)}\s*:\s*)([^#\n]*)(.*)$", re.M)
    rendered = yaml.safe_dump(value, allow_unicode=True, default_flow_style=True).strip().removesuffix("...").strip()
    if pat.search(text):
        text = pat.sub(lambda m: f"{m.group(1)}{rendered}  {m.group(3).strip()}".rstrip(), text, count=1)
        CONFIG_FILE.write_text(text, encoding="utf-8")
    d = CFG
    for k in path_keys[:-1]:
        d = d.setdefault(k, {})
    d[key] = value


def set_config_value(path, value):
    """config.yaml-ийн ЯГ тэр түвшний утгыг (жишээ нь sources → app_notifications → enabled) солино эсвэл нэмнэ.
    Тайлбар, бусад тохиргоо хэвээр. Засвар бусад утгыг өөрчилсөн бол бичихгүй, алдаа шиднэ."""
    import copy
    import re
    text = CONFIG_FILE.read_text(encoding="utf-8") if CONFIG_FILE.exists() else ""
    want = copy.deepcopy(yaml.safe_load(text) or {})
    d = want
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[path[-1]] = value
    lines = text.splitlines()
    shown = yaml.safe_dump(value, allow_unicode=True, default_flow_style=True).strip().removesuffix("...").strip()

    def indent(s):
        return len(s) - len(s.lstrip(" "))
    lo, hi, level = 0, len(lines), 0
    for depth, k in enumerate(path):
        at = next((i for i in range(lo, hi) if re.match(rf"^ {{{level}}}{re.escape(k)}\s*:", lines[i])), None)
        if at is None:                                       # байхгүй бол эцгийнхээ эхэнд нэмнэ
            new = [" " * (level + 2 * j) + f"{x}:" for j, x in enumerate(path[depth:])]
            new[-1] += " " + shown
            pos = lo if depth else len(lines)
            lines[pos:pos] = new
            break
        if depth == len(path) - 1:
            m = re.match(r"^(\s*[^:#]+:)\s*(?:\"[^\"]*\"|'[^']*'|[^#]*?)(\s*#.*)?$", lines[at])
            lines[at] = f"{m[1]} {shown}{('  ' + m[2].strip()) if m[2] else ''}"
            break
        end = at + 1
        while end < hi and (not lines[end].strip() or lines[end].lstrip().startswith("#") or indent(lines[end]) > level):
            end += 1
        kids = [indent(x) for x in lines[at + 1:end] if x.strip() and not x.lstrip().startswith("#")]
        lo, hi, level = at + 1, end, kids[0] if kids else level + 2
    out = "\n".join(lines) + "\n"
    if yaml.safe_load(out) != want:
        raise RuntimeError("config.yaml could not be changed safely. Please edit it by hand.")
    CONFIG_FILE.with_name("config.backup.yaml").write_text(text, encoding="utf-8")
    CONFIG_FILE.write_text(out, encoding="utf-8")
    d = CFG
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[path[-1]] = value


def now():
    return datetime.datetime.now(TZ)


def source_enabled(name):
    return bool(CFG.get("sources", {}).get(name, {}).get("enabled"))


def gemini_key():
    return (CFG.get("gemini", {}) or {}).get("api_key") or os.environ.get("GEMINI_API_KEY", "")


def greeting():
    h = now().hour
    if EN():
        return "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"
    if h < 11:
        return "Өглөөний мэнд"
    if h < 17:
        return "Өдрийн мэнд"
    return "Оройн мэнд"


def python_exe(windowless=True):
    exe = pathlib.Path(sys.executable)
    if windowless and exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        return str(exe.parent / "pythonw.exe")
    return str(exe)
