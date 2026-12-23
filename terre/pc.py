"""Компьютерийг дуугаар (эсвэл бичгээр) удирдах: программ, сайт, цонх, дуу, товчлуур, бичих, дарах, хайх, сануулга…

Хоёр үе шат:
  1) Энгийн тушаалыг (“open Chrome”, “volume 40”, “хром нээ”) ЭНД, интернэт, Gemini-гүйгээр шууд ойлгоно — хурдан, үнэгүй.
  2) Чөлөөт, олон алхамтай тушаалыг brain.plan_pc (жижиг Gemini дуудлага, зөвхөн таны хэлсэн үг очно) алхмууд болгоно.
Аль ч замаас ирсэн алхам зөвхөн DO доторх үйлдэл байж чадна (check_steps).

Хатуу дүрэм:
- Мэйл, чатын цонхонд Enter, “Send” дарахгүй — илгээх нь үргэлж эзний өөрийн товч.
- Файл устгахгүй: Explorer дотор Delete дарахгүй. Командын цонх (cmd, PowerShell, Run, regedit)-д бичихгүй. Нууц үгийн талбарт бичихгүй.
- Унтраах, дахин асаах, гарах, унтуулах, бүх цонх хаах, төлөх/илгээх/устгах маягийн товч — заавал “yes” гэж байж хийнэ.
- Программыг хүчээр зогсоохгүй: X дарсантай адил хаана, хадгалаагүй бол программ өөрөө асууна.
"""
import datetime
import difflib
import logging
import os
import re
import threading
import time
import urllib.parse
import uuid

from . import pc_mn, reminders, winctl
from .config import CFG, DEMO, EN, now
from .reminders import duration, number, when

log = logging.getLogger("terre.pc")


class PcError(Exception):
    """Эзэнд шууд хэлэх, ойлгомжтой шалтгаан."""


def L(mn, en):
    return en if EN() else mn


def enabled():
    return (CFG.get("pc") or {}).get("enabled", True) is not False


# ======================= Юуг нээж чадах вэ =======================
SITES = {
    "youtube": ("YouTube", "https://www.youtube.com"), "gmail": ("Gmail", "https://mail.google.com"), "google": ("Google", "https://www.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"), "google calendar": ("Google Calendar", "https://calendar.google.com"),
    "google docs": ("Google Docs", "https://docs.google.com/document"), "google sheets": ("Google Sheets", "https://docs.google.com/spreadsheets"),
    "google slides": ("Google Slides", "https://docs.google.com/presentation"), "google forms": ("Google Forms", "https://docs.google.com/forms"),
    "google classroom": ("Google Classroom", "https://classroom.google.com"), "google meet": ("Google Meet", "https://meet.google.com"),
    "google translate": ("Google Translate", "https://translate.google.com"), "google maps": ("Google Maps", "https://maps.google.com"),
    "facebook": ("Facebook", "https://www.facebook.com"), "messenger": ("Messenger", "https://www.messenger.com"),
    "instagram": ("Instagram", "https://www.instagram.com"), "chat gpt": ("ChatGPT", "https://chatgpt.com"), "claude": ("Claude", "https://claude.ai"),
    "gemini": ("Gemini", "https://gemini.google.com"), "wikipedia": ("Wikipedia", "https://www.wikipedia.org"), "github": ("GitHub", "https://github.com"),
    "canva": ("Canva", "https://www.canva.com"), "netflix": ("Netflix", "https://www.netflix.com"),
}
FOLDERS = {"desktop": ("Desktop", "shell:Desktop"), "downloads": ("Downloads", "shell:Downloads"), "documents": ("Documents", "shell:Personal"),
           "pictures": ("Pictures", "shell:My Pictures"), "videos": ("Videos", "shell:My Video"), "music folder": ("Music", "shell:My Music"),
           "recycle bin": ("Recycle Bin", "shell:RecycleBinFolder"), "this pc": ("This PC", "shell:MyComputerFolder")}
SETTINGS = {"settings": "", "wifi settings": "network-wifi", "bluetooth settings": "bluetooth", "display settings": "display", "sound settings": "sound",
            "battery settings": "batterysaver", "windows update": "windowsupdate", "app settings": "appsfeatures", "language settings": "regionlanguage",
            "mouse settings": "mousetouchpad", "printer settings": "printers", "notification settings": "notifications",
            "background settings": "personalization-background", "storage settings": "storagesense", "keyboard settings": "easeofaccess-keyboard"}
# ердийн нэр → (Start цэсэнд хайх нэр, процесс, эхлүүлэх файл)
APPS = {
    "word": ("Word", "winword.exe", "winword.exe"), "excel": ("Excel", "excel.exe", "excel.exe"), "powerpoint": ("PowerPoint", "powerpnt.exe", "powerpnt.exe"),
    "outlook": ("Outlook", "outlook.exe olk.exe", "outlook.exe"), "chrome": ("Google Chrome", "chrome.exe", "chrome.exe"),
    "edge": ("Microsoft Edge", "msedge.exe", "msedge.exe"), "notepad": ("Notepad", "notepad.exe", "notepad.exe"),
    "calculator": ("Calculator", "calculatorapp.exe calc.exe", "calc.exe"), "paint": ("Paint", "mspaint.exe", "mspaint.exe"),
    "file explorer": ("File Explorer", "explorer.exe", "explorer.exe"), "control panel": ("Control Panel", "", "control.exe"),
    "task manager": ("Task Manager", "taskmgr.exe", "taskmgr.exe"), "telegram": ("Telegram", "telegram.exe", ""), "viber": ("Viber", "viber.exe", ""),
    "discord": ("Discord", "discord.exe", ""), "zoom": ("Zoom", "zoom.exe", ""), "teams": ("Microsoft Teams", "ms-teams.exe teams.exe", ""),
    "photos": ("Photos", "photos.exe", ""), "camera": ("Camera", "windowscamera.exe", ""), "school manager": ("School Manager", "schoolmanager.exe", ""),
    "whatsapp": ("WhatsApp", "whatsapp.exe", ""), "spotify": ("Spotify", "spotify.exe", ""),
}
# Өөр нэр, монгол нэр, англи дуу таних загварын сонсдог хэлбэр → дээрх түлхүүр
ALIAS = {
    "ворд": "word", "microsoft word": "word", "эксел": "excel", "иксел": "excel", "эксэл": "excel", "microsoft excel": "excel", "power point": "powerpoint",
    "пауэрпойнт": "powerpoint", "павэрпойнт": "powerpoint", "паверпойнт": "powerpoint", "powerpoint": "powerpoint", "аутлүүк": "outlook", "хром": "chrome",
    "google chrome": "chrome", "гүүгл хром": "chrome", "эдж": "edge", "microsoft edge": "edge", "note pad": "notepad", "ноутпад": "notepad", "нотпад": "notepad",
    "тооны машин": "calculator", "калькулятор": "calculator", "calc": "calculator", "пэйнт": "paint", "explorer": "file explorer", "files": "file explorer",
    "my files": "file explorer", "файлууд": "file explorer", "my computer": "this pc", "миний компьютер": "this pc", "телеграм": "telegram", "телеграмм": "telegram",
    "вайбер": "viber", "fiber": "viber", "viper": "viber", "дискорд": "discord", "зүүм": "zoom", "microsoft teams": "teams", "камер": "camera",
    "скүүл менежер": "school manager", "сургуулийн менежер": "school manager", "ютуб": "youtube", "ютүб": "youtube", "you tube": "youtube", "жимэйл": "gmail",
    "жимайл": "gmail", "g mail": "gmail", "my mail": "gmail", "гүүгл": "google", "гугл": "google", "browser": "google", "the browser": "google", "браузер": "google",
    "internet": "google", "интернет": "google", "интернэт": "google", "drive": "google drive", "драйв": "google drive", "гүүгл драйв": "google drive",
    "calendar": "google calendar", "my calendar": "google calendar", "календарь": "google calendar", "календар": "google calendar", "docs": "google docs",
    "sheets": "google sheets", "slides": "google slides", "forms": "google forms", "classroom": "google classroom", "classroom google": "google classroom",
    "translator": "google translate", "translate": "google translate", "google translator": "google translate", "орчуулагч": "google translate", "maps": "google maps",
    "газрын зураг": "google maps", "фейсбүк": "facebook", "фэйсбүк": "facebook", "фейсбук": "facebook", "фэйсбук": "facebook", "ютүүб": "youtube", "ю түүб": "youtube", "ю туб": "youtube", "жи мэйл": "gmail",
    "миний мэйл": "gmail", "ексел": "excel", "эксэль": "excel", "поверпойнт": "powerpoint", "пауэр пойнт": "powerpoint", "павер пойнт": "powerpoint", "паур пойнт": "powerpoint",
    "вайбэр": "viber", "тооцоолуур": "calculator", "тэмдэглэлийн дэвтэр": "notepad", "ноут пад": "notepad", "канва": "canva", "клод": "claude", "жемини": "gemini", "жэминай": "gemini",
    "нетфликс": "netflix", "википедиа": "wikipedia", "википеди": "wikipedia", "гүүгл мап": "google maps", "гүүгл док": "google docs", "гүүгл шийт": "google sheets", "гүүгл классрум": "google classroom",
    "классрум": "google classroom", "гүүгл мийт": "google meet", "мийт": "google meet", "гүүгл форм": "google forms", "скүүл менежэр": "school manager", "скул менежер": "school manager",
    "вацап": "whatsapp", "спотифай": "spotify", "вай фай тохиргоо": "wifi settings", "дууны тохиргоо": "sound settings", "дэлгэцийн тохиргоо": "display settings",
    "фэйсбүүк": "facebook", "фейсбүүк": "facebook", "facebook messenger": "messenger", "мессенжер": "messenger", "мессэнжер": "messenger",
    "инстаграм": "instagram", "chatgpt": "chat gpt", "чат жипити": "chat gpt", "download": "downloads", "my downloads": "downloads", "downloads folder": "downloads",
    "татсан файлууд": "downloads", "татсан файлын": "downloads", "татаж авсан файлууд": "downloads", "зургийн": "pictures", "баримтын": "documents", "татсан файл": "downloads", "my documents": "documents", "documents folder": "documents", "баримтууд": "documents",
    "pictures folder": "pictures", "зургууд": "pictures", "desktop folder": "desktop", "recycle": "recycle bin", "trash": "recycle bin", "хогийн сав": "recycle bin",
    "тохиргоо": "settings", "windows settings": "settings", "wi-fi settings": "wifi settings", "wi fi settings": "wifi settings", "вайфай тохиргоо": "wifi settings",
    "блютүүс тохиргоо": "bluetooth settings", "update settings": "windows update", "sound": "sound settings", "display": "display settings",
}
TED_NAMES = {"ted", "ted dashboard", "the dashboard", "dashboard", "your dashboard", "your window", "самбар", "тэд", "тэдийн самбар"}
_VENDOR = re.compile(r"\b(microsoft|google|adobe|the|app|application|program|programme|\d{4}|desktop|lite|программ|програм|апп)\b", re.I)


def _key(s):
    s = " ".join(re.sub(r"[“”\"'‘’«»]", "", (s or "").lower()).split())
    s = re.sub(r"^(the|my|a|an)\s+", "", s) if s not in ALIAS else s
    return re.sub(r"\s+(app|application|program|website|site|page|window|programme|программ|програм|апп|сайт|цонх)$", "", s)


def _similar(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _app_score(q, name):
    n = " ".join(name.lower().split())
    if q == n:
        return 1.0
    core = " ".join(_VENDOR.sub(" ", n).split()) or n
    qc = " ".join(_VENDOR.sub(" ", q).split()) or q
    if qc == core:
        return .97
    qt, nt = qc.split(), re.split(r"[^\w]+", core)
    if all(t in nt for t in qt):
        return .92 - .01 * (len(nt) - len(qt))
    if len(qc) > 3 and qc.replace(" ", "") == core.replace(" ", ""):
        return .95
    return _similar(qc, core) * .95 if len(qc) > 3 else 0


def _user_folders():
    try:
        from . import organizer
        return {os.path.basename(os.path.normpath(f["path"])).lower(): f["path"] for f in organizer.folders_overview() if f.get("path")}
    except Exception:
        return {}


def resolve(what, floor=.82):
    """Нэр → {"kind", "name", "target", "exe"} эсвэл None. floor: хэр төстэйг зөвшөөрөх (буруу сонссон үг)."""
    q = _key(what)
    if not q:
        return None
    if q in TED_NAMES:
        return {"kind": "ted", "name": "TED", "target": "", "exe": ""}
    q = ALIAS.get(q, q)
    apps = winctl.apps()

    def app(key):
        title, exe, start = APPS[key]
        best = max(apps, key=lambda a: _app_score(title.lower(), a[0]), default=None)
        if best and _app_score(title.lower(), best[0]) >= .9:
            return {"kind": "app", "name": title, "target": best[1], "exe": exe}
        return {"kind": "app", "name": title, "target": start, "exe": exe}

    def known(k):
        if k in APPS:
            r = app(k)
            if not r["target"] and k in SITES:
                return {"kind": "site", "name": SITES[k][0], "target": SITES[k][1], "exe": ""}
            return r
        if k in SITES:
            return {"kind": "site", "name": SITES[k][0], "target": SITES[k][1], "exe": ""}
        if k in FOLDERS:
            return {"kind": "folder", "name": FOLDERS[k][0], "target": FOLDERS[k][1], "exe": "explorer.exe"}
        if k in SETTINGS:
            return {"kind": "settings", "name": k.capitalize(), "target": "ms-settings:" + SETTINGS[k], "exe": ""}
        return None
    if r := known(q):
        return r
    if m := re.fullmatch(r"(?:drive ([a-z])|([a-z]) drive|([a-z]) диск|([a-z]):\\?)", q):
        d = next(x for x in m.groups() if x).upper()
        return {"kind": "folder", "name": f"{d}: drive", "target": f"{d}:\\", "exe": "explorer.exe"}
    dom = re.sub(r"\s+dot\s+|\s+цэг\s+", ".", q)
    if m := re.fullmatch(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?", dom):
        return {"kind": "site", "name": m[1], "target": "https://" + m[1] + (m[2] or ""), "exe": ""}
    for n, p in _user_folders().items():
        if q in (n, n + " folder"):
            return {"kind": "folder", "name": os.path.basename(p), "target": p, "exe": "explorer.exe"}
    best = max(((_app_score(q, n), n, t) for n, t in apps), default=None)
    names = [*APPS, *SITES, *FOLDERS, *SETTINGS, *ALIAS]
    near = max(names, key=lambda k: _similar(q, k))
    ns = _similar(q, near) if len(q) > 3 else 0
    if best and best[0] >= max(floor, ns):
        return {"kind": "app", "name": best[1], "target": best[2], "exe": ""}
    if ns >= floor:
        return known(ALIAS.get(near, near))
    return None


# ======================= Цонх олох =======================
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe"}
CHAT_EXE = {"telegram.exe", "viber.exe", "discord.exe", "whatsapp.exe", "slack.exe", "teams.exe", "ms-teams.exe", "outlook.exe", "olk.exe",
            "hxoutlook.exe", "thunderbird.exe", "skype.exe", "messenger.exe"}
CHAT_TITLE = re.compile(r"gmail|outlook|messenger|facebook|instagram|whatsapp|telegram|slack|discord|teams|google chat|\bchat\b|viber|yahoo mail|\bmail\b", re.I)
TERMINALS = {"cmd.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe", "conhost.exe", "openconsole.exe", "regedit.exe",
             "mmc.exe", "bash.exe", "mintty.exe", "wscript.exe", "python.exe", "wsl.exe"}


def is_chat(win):
    return win.exe in CHAT_EXE or (win.exe in BROWSERS and bool(CHAT_TITLE.search(win.title)))


def is_terminal(win):
    return win.exe in TERMINALS or (win.cls == "#32770" and win.exe == "explorer.exe" and win.title.lower() in ("run", "ажиллуулах"))


def find_window(what):
    """Нээлттэй цонхыг нэрээр нь: “word”, “budget file”, “youtube”."""
    q = _key(what)
    q = ALIAS.get(q, q)
    wins = [x for x in winctl.windows() if not x.is_ted]
    if q in APPS:
        exes = APPS[q][1].split()
        if hit := next((x for x in wins if x.exe in exes), None):
            return hit
    if q in SETTINGS:
        q = "settings"
    qt = [t for t in re.split(r"\W+", q) if t not in ("the", "file", "document", "window", "tab", "")]
    if not qt:
        return None

    def score(x):
        title = x.title.lower()
        toks = re.split(r"\W+", title) + [x.exe.removesuffix(".exe")]
        return sum(1 for t in qt if t in toks or (len(t) > 3 and t in title)) / len(qt)
    best = max(wins, key=score, default=None)
    return best if best and score(best) >= .99 else None


# ======================= Тушаалыг эндээ ойлгох =======================
_PRE = re.compile(r"^(?:(?:hey|ok|okay)[\s,]+)?ted[\s,.!]+|^хэй тэд[\s,.!]*|^тэд,\s*|^(?:please|can you|could you|would you|will you|i want you to|i need you to|"
                  r"i want to|i'd like to|i would like to|let's|now|just|then|and|also|so|okay|ok|well|за|одоо|тэгээд|надад)[\s,]+", re.I)
_POST = re.compile(r"[\s,]+(?:please|for me|right now|now|sir|ted|thanks|thank you|thank you ted|will you|would you|баярлалаа)$", re.I)


def clean(text, post=True):
    t = " ".join((text or "").replace("’", "'").split()).strip()
    t = re.sub(r"[\s.!?…,]+$", "", t) if post else t
    while (m := _PRE.sub("", t, count=1)) != t and m:
        t = m
    if not post:
        return t
    while (m := _POST.sub("", t)) != t and m:
        t = m
    return t.strip(" ,")


def _s(do, **kw):
    return {"do": do, **kw}


_NUM = r"(\d{1,3}\s*%?|[a-z]+(?:[ -][a-z]+)?)"
_LVL = r"(?:\s+(?:by|to|at)?\s*(.+?)(?:\s*(?:percent|per cent|%))?)?"
KEYS = {   # хэлэх үг → товчлуур
    "copy|copy (?:it|this|that)|хуул|үүнийг хуул": "ctrl+c", "paste|paste (?:it|this|that|here|it here)|буулга|энд буулга": "ctrl+v", "cut|cut (?:it|this|that)": "ctrl+x",
    "undo|undo (?:it|this|that)|буцаа": "ctrl+z", "redo|redo (?:it|this|that)": "ctrl+y", "select all|select everything|бүгдийг сонго": "ctrl+a",
    "save|save (?:it|this|the file|the document|this file|my work)|хадгал|үүнийг хадгал|файлыг хадгал": "ctrl+s", "print|print (?:it|this|the page|this page)|хэвлэ": "ctrl+p",
    "find|find on (?:the|this) page": "ctrl+f", "new tab|open (?:a |the )?new tab|шинэ таб(?: нээ)?": "ctrl+t",
    "close (?:the |this )?tab|таб(?:ыг|аа)? хаа": "ctrl+w", "next tab|дараагийн таб": "ctrl+tab", "previous tab|last tab|өмнөх таб": "ctrl+shift+tab",
    "reopen (?:the )?(?:closed )?tab": "ctrl+shift+t", "refresh|refresh (?:the |this )?page|reload(?: (?:the |this )?page)?|шинэчил": "f5",
    "go back|back|буц|өмнөх хуудас": "alt+left", "go forward|forward": "alt+right", "zoom in": "ctrl+plus", "zoom out": "ctrl+minus", "reset zoom|normal zoom": "ctrl+0",
    "full screen|make it full screen|exit full screen|бүтэн дэлгэц": "f11", "page down|next page": "page down", "page up": "page up",
    "(?:go|scroll) to (?:the )?top|top of the page|хамгийн дээш(?: оч| гүйлгэ)?": "ctrl+home",
    "(?:go|scroll) to (?:the )?(?:bottom|end)|bottom of the page|хамгийн доош(?: оч| гүйлгэ)?": "ctrl+end", "new line|next line|шинэ мөр": "newline",
    "new window|open (?:a )?new window": "ctrl+n", "new document|new file": "ctrl+n", "start menu|open (?:the )?start menu": "win",
    "bold|make it bold": "ctrl+b", "italic|make it italic": "ctrl+i", "underline|underline it": "ctrl+u",
}
_KEYS = [(re.compile(f"(?:{p})", re.I), k) for p, k in KEYS.items()]
_KEYNAME = {"энтер": "enter", "enter key": "enter", "escape key": "escape", "эскейп": "escape", "таб": "tab", "space bar": "space", "spacebar": "space",
            "back space": "backspace", "зай": "space", "arrow down": "down", "down arrow": "down", "arrow up": "up", "up arrow": "up", "left arrow": "left",
            "right arrow": "right", "return": "enter"}
_VERB = r"(?:open up|open|launch|bring up)"
_MNSUF = re.compile(r"(?:-?(?:ийгээ|ыгаа|гаа|гээ|гоо|гөө|ийг|ыг|г)|(?<=[^\W\d_]{3})(?:аа|ээ|оо|өө))$", re.I)


def _target(what):
    """“Word”, “Word-ийг”, “хромоо” → нээж болох зүйл байвал түүний нэр."""
    r = resolve(what)
    if not r and re.search(r"[а-яөүё]", what, re.I):
        r = resolve(_MNSUF.sub("", what.strip()))
    return r


def _combo(s):
    """“control s”, “ctrl + shift + t”, “enter”, “page down” → "ctrl+s"."""
    s = re.sub(r"\s*\+\s*", " ", s.lower().strip()).replace("windows key", "win")
    s = _KEYNAME.get(s, s)
    if s in winctl.VK:
        return s
    toks, out = s.split(), []
    while toks and toks[0] in ("ctrl", "control", "alt", "shift", "win", "windows"):
        out.append({"control": "ctrl", "windows": "win"}.get(toks[0], toks[0]))
        toks = toks[1:]
    rest = _KEYNAME.get(" ".join(toks), " ".join(toks))
    if out and not rest:
        return "+".join(out) if out == ["win"] else None
    if rest in winctl.VK or (len(rest) == 1 and rest.isascii() and rest.isalnum() and out):
        return "+".join([*out, rest])
    return None


def _open(m):
    r = _target(m[1])
    return _s("open", what=r["name"]) if r else None


def _close(m):
    what = m[1]
    if re.fullmatch(r"(?:it|this|that|(?:the |this |that |current )?(?:window|program|app|file|document)|үүнийг|цонх(?:ыг|оо)?|энэ цонхыг|программыг)", what, re.I):
        return _s("close")
    if re.fullmatch(r"(?:all (?:the )?windows|all (?:the )?(?:apps|programs)|everything|бүх цонх(?:ыг|оо)?|бүгдийг)", what, re.I):
        return _s("close", what="*")
    r = _target(what)
    if r:
        return _s("close", what=r["name"])
    if winctl.IS_WIN and not re.search(r"\b(month|сар)", what, re.I) and find_window(what):
        return _s("close", what=what)
    return None


def _switch(m):
    r = _target(m[1])
    if r:
        return _s("switch", what=r["name"])
    return _s("switch", what=m[1]) if winctl.IS_WIN and find_window(m[1]) else None


def _level(do, up, m):
    n = number(m[1]) if m.lastindex and m[1] else None
    if m.lastindex and m[1] and n is None:
        return None
    if n is not None and re.search(r"\bto\b", m[0]):
        return _s(do, to=n)
    return _s(do, by=(n or 10) * (1 if up else -1))


def _snap(m, side):
    what = (m[1] or "").strip()
    if not what or re.fullmatch(r"(?:it|this|(?:the |this )?window)", what, re.I):
        return _s("window", how=side)
    r = _target(what)
    return _s("window", how=side, what=r["name"]) if r else None


def _click(m, **kw):
    name = re.sub(r"^(?:on|the)\s+", "", re.sub(r"^(?:on)\s+", "", m[1].strip()), flags=re.I)
    name = re.sub(r"\s+(?:button|link|tab|menu|icon|option|товч|холбоос|цэс)(?:ийг|ыг|г)?$", "", name, flags=re.I).strip("“”\"' ")
    return _s("click", name=name, **kw) if 0 < len(name) <= 60 else None


def _press(m):
    times = 1
    what = m[1].strip()
    if t := re.search(r"\s+(twice|(\w+) times)$", what, re.I):
        times = 2 if t[1].lower() == "twice" else number(t[2]) or 1
        what = what[:t.start()]
    c = _combo(re.sub(r"\s+(?:key|button|товч)$", "", re.sub(r"^the\s+", "", what, flags=re.I), flags=re.I))
    if c:
        return _s("keys", combo=c, times=min(times, 20))
    return _click(m) if re.search(r"\b(button|link|the)\b", m[1], re.I) else None


def _scroll(d, m):
    return _s("scroll", dir=d, amount={"a little": 3, "a bit": 3, "a lot": 20, "бага зэрэг": 3, "их": 20}.get((m[1] or "").strip().lower(), 8))


def _remind(text, at, kind="reminder"):
    return _s("remind", text=text, at=at.isoformat(), kind=kind) if at else None


def _in(secs):
    return now() + datetime.timedelta(seconds=secs) if secs else None


_U = r"(?:seconds?|secs?|minutes?|mins?|hours?|days?)"
_DUR = rf"((?:\d+|[a-z]+(?:[ -][a-z]+)?)[ -]{_U}(?: and (?:a half|\w+(?: \w+)? {_U}))?|half an hour|an hour and a half)"
_MNN = r"(?:\d+|[а-яөүё]+(?: [а-яөүё]+)?)"
_MNDUR = rf"({_MNN} ?(?:секунд|минут|цаг|хоног|өдөр)|хагас цаг|цаг хагас)(?:ын|ийн|ний|ы|и|ийн)?"
# (хэв, үйлдэл) — дараалал чухал: тодорхой нь эхэнд
_RULES = [
    # --- TED өөрөө ---
    (r"(?:start |turn on |enter )?(?:control mode|voice control|hands[- ]free(?: mode)?)(?: on)?|keep listening(?: to me)?|stay with me|(?:удирдлагын горим|тасралтгүй сонс|үргэлжлүүлэн сонс|сонсоод бай)\S*(?: асаа\S*)?",
     lambda m: _s("control", on=True)),
    (r"(?:stop|end|exit|turn off|leave) (?:listening|control mode|voice control|hands[- ]free(?: mode)?|dictation|dictating)|that(?:'s| is) all|сонсохоо (?:боль|зогс)\S*", lambda m: _s("control", on=False)),
    (r"(?:start |take |begin )?(?:dictation|dictating|a dictation)|dictate|take a note here|(?:би хэлье,? )?(?:чи )?(?:хэлснийг минь|миний хэлснийг|хэлснийг) бич\S*|бичүүл(?:ье|эх)\S*|диктант",
     lambda m: _s("dictate")),
    (r"what can (?:you do|i say)|help(?: me)?|show (?:me )?(?:the )?(?:voice )?commands|юу хийж чадах вэ|чи юу чаддаг(?: вэ)?|тусламж", lambda m: _s("help")),
    # --- Цаг ---
    (r"(?:what time is it|what(?:'s| is) the time|tell me the time|time)|(?:одоо )?(?:хэдэн цаг болж байна|цаг хэд болж байна|хэдэн цаг болж байгаа)(?: вэ| бэ)?", lambda m: _s("tell", what="time")),
    (r"what(?:'s| is) (?:the date|today's date|the date today)|what day is (?:it|today)(?: today)?|(?:өнөөдөр )?хэдний өдөр(?: вэ| бэ)?|өнөөдөр ямар гариг(?: вэ| бэ)?", lambda m: _s("tell", what="date")),
    (r"(?:how much |what(?:'s| is) (?:the |my )?)?battery(?: level| (?:do i have|is left)(?: left)?)?|how much battery (?:do i have|is left)(?: left)?|батарей хэд(?:эн хувь)?\S*(?: байна| вэ)*", lambda m: _s("tell", what="battery")),
    # --- Сануулга, таймер ---
    (rf"(?:set |start )?(?:a |the )?(?:timer|countdown)(?: for| of)? {_DUR}", lambda m: _remind("", _in(duration(m[1])), "timer")),
    (rf"(?:set |start )?(?:a |an )?{_DUR} timer", lambda m: _remind("", _in(duration(m[1])), "timer")),
    (r"(?:set |start )?(?:an? |the )?alarm (?:for |at )?(.+)|wake me(?: up)? (?:at )?(.+)", lambda m: _remind("", when(m[1] or m[2], morning=True), "alarm")),
    (rf"remind me in {_DUR} (?:to|about|that) (.+)", lambda m: _remind(m[2], _in(duration(m[1])))),
    (rf"in {_DUR},? remind me (?:to|about|that) (.+)", lambda m: _remind(m[2], _in(duration(m[1])))),
    (rf"remind me (?:to |about |that )(.+) in {_DUR}", lambda m: _remind(m[1], _in(duration(m[2])))),
    (r"remind me ((?:at|today|tomorrow|tonight)\b.{0,30}?) (?:to|about|that) (.+)", lambda m: _remind(m[2], when(m[1]))),
    (r"remind me (?:to |about |that )(.+?) ((?:today |tomorrow |tonight )?at .{1,30}|tomorrow at .{1,30})", lambda m: _remind(m[1], when(m[2]))),
    (rf"{_MNDUR} (?:дараа|дотор) (.+?)(?:-?(?:ийг|ыг|г|аа|ээ))?(?: гэж| гэдгийг)? сануул\S*(?: өг\S*)?", lambda m: _remind(m[2], _in(duration(m[1])))),
    (rf"{_MNDUR} таймер(?:ыг|аа)?(?: тавь\S*| асаа\S*| эхлүүл\S*)?", lambda m: _remind("", _in(duration(m[1])), "timer")),
    (r"((?:маргааш |өнөөдөр |нөгөөдөр )?(?:өглөө |орой |үдээс хойш )?\S+(?: \S+)? цагт) (.+?)(?: гэж| гэдгийг) сануул\S*(?: өг\S*)?", lambda m: _remind(m[2], when(m[1]))),
    (r"(?:cancel|stop|delete|remove|clear)(?: all)?(?: the| my)? (?:timers?|reminders?|alarms?)|(?:таймер|сануулга|сэрүүлэг)(?:ыг|уудыг|аа)? (?:цуцал|болиул|зогсоо)\S*", lambda m: _s("reminders", op="cancel")),
    (r"(?:what|which|show(?: me)?|list)(?: are)?(?: my| the)? (?:timers|reminders|alarms)(?: do i have)?|how much time is left|(?:ямар )?сануулга(?:нууд)?(?: байна| харуул)?(?: вэ)?", lambda m: _s("reminders", op="list")),
    # --- Дуу, дэлгэц ---
    (r"(?:volume|sound) up|(?:turn|put) (?:it|the volume|the sound) up(?: by (.+))?|turn up the (?:volume|sound)(?: by (.+))?|(?:make it )?louder|raise the volume|increase the volume(?: by (.+))?|дууг? (?:чангал|нэм|ихэсгэ)\S*",
     lambda m: _s("volume", by=number(next((g for g in m.groups() if g), "10")) or 10)),
    (r"(?:volume|sound) down|(?:turn|put) (?:it|the volume|the sound) down(?: by (.+))?|turn down the (?:volume|sound)(?: by (.+))?|(?:make it )?quieter|lower the volume|decrease the volume(?: by (.+))?|дууг? (?:багасга|намсга|сулруул|бага болго)\S*",
     lambda m: _s("volume", by=-(number(next((g for g in m.groups() if g), "10")) or 10))),
    (r"(?:maximum|max|full) volume|volume (?:maximum|max|full)|дууг? (?:дээд зэргээр|бүрэн) \S+", lambda m: _s("volume", to=100)),
    (r"(?:(?:set|put|turn|change) (?:the )?)?(?:volume|sound) (?:to |at )?(.+)|дууг? (.+?)(?: хувь| процент|%)?(?: болго\S*| тавь\S*)?",
     lambda m: _s("volume", to=n) if (n := number(m[1] or m[2])) is not None and n <= 100 else None),
    (r"unmute(?: (?:it|the sound|the computer))?|on mute|turn (?:the )?sound on|turn on the sound|дууг? нээ\S*", lambda m: _s("mute", on=False)),
    (r"mute(?: (?:it|the sound|the computer|the volume))?|turn (?:the )?sound off|turn off the sound|be quiet|silence|дууг? хаа\S*|чимээгүй(?: болго\S*)?", lambda m: _s("mute", on=True)),
    (r"brighter|(?:brightness|turn (?:the )?brightness) up|(?:turn up|increase|raise) the brightness|make the screen brighter|дэлгэц(?:ийг)? (?:гэрэлтүүл|тод болго|тодруул)\S*", lambda m: _s("brightness", by=20)),
    (r"darker|dimmer|(?:brightness|turn (?:the )?brightness) down|(?:turn down|decrease|lower|reduce) the brightness|(?:make the screen darker|dim the screen)|дэлгэц(?:ийг)? (?:бүдгэрүүл|бүдэг болго|харанхуйл)\S*", lambda m: _s("brightness", by=-20)),
    (r"(?:(?:set|put|change) (?:the )?)?(?:screen )?brightness (?:to |at )?(.+)", lambda m: _s("brightness", to=n) if (n := number(m[1])) is not None and n <= 100 else None),
    # --- Хөгжим, видео ---
    (r"play|pause|resume|(?:play|pause|stop|resume|continue) (?:the |this )?(?:music|video|song|it|media|playback)|(?:дуу|видео|бичлэг)(?:г|ог)? (?:тоглуул|зогсоо|үргэлжлүүл)\S*", lambda m: _s("media", key="play pause")),
    (r"(?:play (?:the )?|skip to (?:the )?)?next (?:song|track|video|one)|skip(?: this)?(?: song| track)?|дараагийн (?:дуу|видео|бичлэг)", lambda m: _s("media", key="next track")),
    (r"(?:play (?:the )?)?(?:previous|last) (?:song|track|video)|өмнөх (?:дуу|видео|бичлэг)", lambda m: _s("media", key="previous track")),
    (r"play (.+?)(?: on youtube)", lambda m: _s("search", q=m[1], where="youtube")),
    # --- Интернэт хайлт ---
    (r"(?:search|look) (?:on )?(youtube|google|wikipedia|google maps|maps|google drive|google images|images|the web|the internet|online|internet) for (.+)", lambda m: _s("search", q=m[2], where=m[1])),
    (r"(?:search(?: for)?|look up|find|look for) (.+?) (?:on|in|at) (youtube|google|wikipedia|google maps|maps|google images|the web|the internet|the net)", lambda m: _s("search", q=m[1], where=m[2])),
    (r"(?:search(?: for)?|look up) (.+?) online", lambda m: _s("search", q=m[1], where="google")),
    (r"google (.{3,})", lambda m: _s("search", q=m[1], where="google") if not _target("google " + m[1]) else None),
    (r"(ютуб|ютүб|youtube|гүүгл|гугл|google|интернэт|интернет|википедиа|wikipedia)-?(?:ээс|эс|аас|ээр|с|д|дээр|дээрээс)? (.+?)(?:-?(?:ийг|ыг|г))? хай\S*(?: өг\S*)?", lambda m: _s("search", q=m[2], where=m[1])),
    (r"(.+?)(?:-?(?:ийг|ыг|г))? (ютуб|ютүб|youtube|гүүгл|гугл|google|интернэт|интернет)-?(?:ээс|эс|аас|ээр|с|д|дээр|дээрээс)? хай\S*(?: өг\S*)?", lambda m: _s("search", q=m[1], where=m[2])),
    # --- Систем ---
    (r"(?:take|make) (?:a )?(?:screenshot|screen shot|picture of (?:the|my) screen)|screenshot|capture the screen|(?:дэлгэцийн зураг|скриншот)(?: ав| дар| хий)?\S*", lambda m: _s("screenshot")),
    (r"lock(?: (?:the |my |this )?(?:computer|pc|screen|laptop|windows|it))?|(?:компьютер(?:ийг|ээ)?|дэлгэц(?:ийг)?|комыг|комоо)? ?түгж\S*", lambda m: _s("power", how="lock")),
    (r"(?:cancel|stop|abort) (?:the )?(?:shut ?down|restart)|don't shut down|унтраахаа боль\S*", lambda m: _s("power", how="cancel")),
    (r"(?:shut ?down|turn off|power off|switch off)(?: (?:the |my |this )?(?:computer|pc|laptop|windows))?|(?:компьютер|ком)(?:ийг|ээ|ыг|оо) унтраа\S*", lambda m: _s("power", how="shutdown")),
    (r"(?:restart|reboot)(?: (?:the |my |this )?(?:computer|pc|laptop|windows))?|(?:компьютер|ком)(?:ийг|ээ|ыг|оо) дахин асаа\S*", lambda m: _s("power", how="restart")),
    (r"(?:go to sleep|sleep|put (?:the |my |this )?(?:computer|pc|laptop) to sleep)|(?:компьютер|ком)(?:ийг|ээ|ыг|оо) унтуул\S*", lambda m: _s("power", how="sleep")),
    (r"(?:sign|log) (?:me )?(?:out|off)(?: of windows)?", lambda m: _s("power", how="sign out")),
    (r"(?:open|start|turn on) (?:windows )?voice access", lambda m: _s("voice access")),
    # --- Цонх ---
    (r"(?:show|go to|see) (?:the |me the |my )?desktop|minimi[sz]e (?:everything|all(?: (?:the )?windows)?)|(?:ажлын талбар|дэлгэцийн талбар)(?:ыг)? (?:харуул|гарга)\S*|бүх цонхыг (?:жижигрүүл|нуу)\S*", lambda m: _s("window", how="desktop")),
    (r"minimi[sz]e(?: (?:it|this|(?:the |this )?window))?|hide (?:it|this|(?:the |this )?window)|цонх(?:ыг|оо)? (?:жижигрүүл|нуу)\S*", lambda m: _s("window", how="minimize")),
    (r"maximi[sz]e(?: (?:it|this|(?:the |this )?window))?|make (?:it|the window) (?:bigger|big)|цонх(?:ыг|оо)? томруул\S*", lambda m: _s("window", how="maximize")),
    (r"restore(?: (?:it|this|(?:the |this )?window))?|make (?:it|the window) (?:smaller|normal)", lambda m: _s("window", how="restore")),
    (r"(?:(?:move|snap|put) (.+?) (?:to |on )?(?:the )?|snap )left(?: (?:side|half))?(?: of the screen)?", lambda m: _snap(m, "left")),
    (r"(?:(?:move|snap|put) (.+?) (?:to |on )?(?:the )?|snap )right(?: (?:side|half))?(?: of the screen)?", lambda m: _snap(m, "right")),
    (r"цонх()(?:ыг|оо)? зүүн \S+(?: \S+)?", lambda m: _snap(m, "left")),
    (r"цонх()(?:ыг|оо)? баруун \S+(?: \S+)?", lambda m: _snap(m, "right")),
    (r"(?:switch|change)(?: the)? windows?|(?:next|other|previous|last) window|switch back|цонх соль\S*", lambda m: _s("switch", what="")),
    # --- Гүйлгэх ---
    (r"(?:scroll|move|go) down( a little| a bit| a lot)?|(?:( бага зэрэг) )?доош(?:оо)?(?: гүйлгэ| гүй| яв)\S*", lambda m: _scroll("down", m)),
    (r"(?:scroll|move|go) up( a little| a bit| a lot)?|(?:( бага зэрэг) )?дээш(?:ээ)?(?: гүйлгэ| гүй| яв)\S*", lambda m: _scroll("up", m)),
    # --- Бичих, дарах ---
    (r"(?:type in|type|write down here|write here)[:,]? (.+)", lambda m: _s("type", text=m[1].strip("“”\""))),
    (r"write [“\"](.+)[”\"]", lambda m: _s("type", text=m[1])),
    (r"бич(?:ээрэй|)[:,] ?(.+)|[“\"](.+)[”\"] гэж бич\S*(?: өг\S*)?", lambda m: _s("type", text=(m[1] or m[2]).strip("“”\""))),
    (r"double[- ]click(?: on)? (.+)", lambda m: _click(m, times=2)),
    (r"right[- ]click(?: on)? (.+)", lambda m: _click(m, button="right")),
    (r"(?:click|tap)(?: on)? (.+)|select (?:the )?(.+? (?:button|link|tab|option))", lambda m: _click(m if m[1] else re.match(r"(.+)", m[2]))),
    (r"(?:press|hit|push) (.+)", _press),
    (r"(.+?)(?:-?(?:ийг|ыг|г))? (?:дээр )?дар(?:аарай|аад өг|ж өг|чих|на уу|)", lambda m: _press(re.match(r"(.+)", _MNSUF.sub("", m[1]) if _combo(_MNSUF.sub("", m[1])) else m[1])) or _click(m)),
    # --- Файл (сүүлд олсон жагсаалтаас) ---
    (r"open (?:it|that|that file|the file|this file|(?:the )?(first|second|third|fourth|fifth|1st|2nd|3rd|last)(?: (?:one|file|result))?|(?:number|file) (\w+))|(?:түүнийг|тэр файлыг|(эхний|нэгдүгээр|хоёр дахь|хоёрдугаар|гурав дахь|гуравдугаар)(?:хийг| файлыг|ыг)?) нээ\S*(?: өг\S*)?",
     lambda m: _s("file", n=_ordinal(m[1] or m[2] or m[3])) if LAST_FILES else None),
    # --- Нээх, хаах, шилжих ---
    (rf"{_VERB} (.+)", _open),
    (r"(?:start|run) (.+)", lambda m: _open(m) if (r := resolve(m[1], .95)) and r["kind"] == "app" else None),      # “run a backup” бол School Manager
    (r"(?:close|exit|quit) (.+)", _close),
    (r"(?:switch to|switch over to|go to|go back to|activate|focus on) (.+)", _switch),
    (r"(.+?) нээ(?:гээд өг\S*|ж өг\S*|гээрэй|чих\S*|нэ үү|х үү|)", _open),
    (r"(.+?) хаа(?:гаад өг\S*|ж өг\S*|гаарай|чих\S*|на уу|)", _close),
    (r"(.+?) (?:руу|рүү|луу|лүү) (?:шилж|оч|ор)\S*(?: өг\S*)?", _switch),
]
RULES = [(re.compile(p, re.I), f) for p, f in _RULES]


def _ordinal(s):
    s = (s or "").lower()
    return {"second": 1, "2nd": 1, "хоёр дахь": 1, "хоёрдугаар": 1, "third": 2, "3rd": 2, "гурав дахь": 2, "гуравдугаар": 2, "fourth": 3, "fifth": 4, "last": -1}.get(
        s, (number(s) or 1) - 1)


LAST_FILES = []          # сүүлд олж өгсөн файлууд (“open the first one”)


def _one(t):
    """Нэг алхам. Танихгүй бол None."""
    if re.search(r"[а-яөүё]", t, re.I) and (r := pc_mn.one(t)):
        return r
    for rx, key in _KEYS:
        if rx.fullmatch(t):
            return _s("keys", combo=key)
    for rx, f in RULES:
        if m := rx.fullmatch(t):
            if r := f(m):
                return r
    return None


_SPLIT = re.compile(r"\s*[,;]?\s+(?:and then|then|and|after that|дараа нь|тэгээд|ба|болон)\s+|\s*[;,]\s+", re.I)


def parse(text):
    """Энгийн тушаал → алхмууд. Бүгдийг нь баттай ойлгоогүй бол None (тэгвэл Gemini шийднэ)."""
    steps = _parse(text)
    if not steps and (m := re.match(r"(?:хэй )?тэд\s+(.+)", text or "", re.I)):           # “Тэд хром нээ” (таслалгүй буулгасан)
        steps = _parse(m[1])
    if steps and steps[0]["do"] == "type" and len(steps) == 1 and (m := re.match(r"(?:type in|type|write down here|write here|бич(?:ээрэй)?[:,])[:,]?\s+(.+)", clean(text, False), re.I)):
        steps[0]["text"] = m[1].strip("“”\"")                   # бичих текстийг яг хэвээр: төгсгөлийн цэг, “thank you” ч текст
    return steps


def _parse(text):
    t = clean(pc_mn.split_chain(text or ""))
    if not t or len(t) > 400:
        return None
    parts = [clean(p) for p in _SPLIT.split(t)]
    if 1 < len(parts) <= 6 and all(parts):
        out, verb = [], None
        tail = re.search(r"\s(нээ|хаа)(?!на)\S*$", parts[-1], re.I)               # “Word, Chrome нээ”
        for p in parts:
            s = _one(p) or (_one(f"{p} {tail[1]}") if tail else None)
            if not s and out and out[-1]["do"] == "window" and (m := re.fullmatch(r"(.+?) (?:on|to) (?:the )?(left|right)(?: side)?", p, re.I)):
                s = _snap(m, m[2].lower())                         # “put Word on the left and Chrome on the right”
            if not s and verb and (r := _target(p)):              # “open Word and Excel”
                s = _s(verb, what=r["name"])
            if not s:
                break
            verb = s["do"] if s["do"] in ("open", "close") else None
            out.append(s)
        else:
            return out
    s = _one(t)
    return [s] if s else None


_LOOKS = re.compile(r"^(?:open|close|launch|start|click|double click|right click|press|type|scroll|switch|minimi[sz]e|maximi[sz]e|move|snap|put|play|pause|mute|"
                    r"turn (?:up|down|on|off|it|the)|remind|set (?:a|an|the) (?:timer|alarm|reminder|volume)|write .+ (?:in|into) (?:word|notepad|excel|this)|search (?:the web|online|google|youtube)|"
                    r"google|dictate|copy|paste|select|restart|shut ?down|lock)\b|(?:нээ|нээгээд өг|дар|гүйлгэ|сануул|шилж|тоглуул)\S*(?: өг\S*)?$", re.I)


# School Manager, мэйл, хурлын тушаал байж болох үг — эдгээрийг эхлээд ерөнхий төлөвлөгч үзнэ (“close November” бол цонх хаах биш)
_SCHOOL = re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|month|timesheet|teachers?|attendance|e?mails?|meetings?|reports?|"
                     r"plans?|curriculum|observations?|tasks?)\b|сар|багш|төлөвл|мэйл|хурал|уулзалт|ирц|тайлан|тооцоо|хөтөлбөр|ажиглалт|даалгавар", re.I)


def looks_like(text):
    """Компьютер удирдах тушаал шиг санагдаж байгаа эсэх (тэгвэл шууд plan_pc, үгүй бол эхлээд ерөнхий төлөвлөгч)."""
    t = clean(text)
    mn = re.search(r"[а-яөүё]", t, re.I) and (pc_mn.canon(t).lower().rpartition(" ")[2] in pc_mn.CONTROL or re.search(r"гэж бич\S*(?: өг\S*)?$", t, re.I))
    return bool(mn or _LOOKS.search(t)) and (not _SCHOOL.search(t) or bool(re.search(r"^remind|сануул|^type", t, re.I)))


# ======================= Алхмыг шалгах =======================
SEARCH = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
          "wikipedia": "https://en.wikipedia.org/w/index.php?search=", "maps": "https://www.google.com/maps/search/",
          "images": "https://www.google.com/search?tbm=isch&q=", "drive": "https://drive.google.com/drive/search?q="}
_WHERE = [("youtube|ютуб|ютүб", "youtube"), ("wiki|вики", "wikipedia"), ("map", "maps"), ("image", "images"), ("drive", "drive")]
RISKY = re.compile(r"\b(send|submit|pay|buy|purchase|order|checkout|check out|delete|remove|erase|format|publish|post|transfer|uninstall|confirm|sign|unsubscribe|discard|don't save)\b"
                   r"|илгээ|төл(?:ө|б)|худалдан ав|захиал|устга|арилга|нийтэл|шилжүүл|баталгаажуул", re.I)
SENDY = re.compile(r"\b(send|reply all|post)\b|илгээ|явуул", re.I)
BLOCKED_KEYS = {"win+r", "win+x", "shift+delete", "ctrl+alt+delete"}
WINDOW_HOW = {"minimize", "maximize", "restore", "left", "right", "desktop"}
POWER = {"lock", "sleep", "shutdown", "restart", "sign out", "cancel"}


def _where(s):
    s = (s or "").lower()
    return next((k for rx, k in _WHERE if re.search(rx, s)), "google")


def _int(v, lo, hi, default=None):
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError):
        return default


def check_steps(raw, text=""):
    """Gemini-ийн буцаасан алхмаас зөвхөн мэддэг, хүчинтэйг нь үлдээнэ. Нэг нь ч буруу бол тэндээс цааш хийхгүй."""
    out = []
    for s in (raw if isinstance(raw, list) else [])[:8]:
        if not isinstance(s, dict):
            break
        do, r = str(s.get("do") or ""), None
        what = " ".join(str(s.get("what") or "").split())[:80]
        if do == "open" and what:
            t = resolve(what, .7)
            if t and t["kind"] == "site" and t["target"] not in {v[1] for v in SITES.values()} \
                    and re.sub(r"\W", "", t["name"].split(".")[-2]) not in re.sub(r"\W|dot|цэг", "", text.lower()):
                r = _s("search", q=what, where="google")            # эзний хэлээгүй хаягийг зохиож нээхгүй
            else:
                r = _s("open", what=t["name"] if t else what)
        elif do in ("close", "switch"):
            r = _s(do, what=what)
        elif do == "window" and s.get("how") in WINDOW_HOW:
            r = _s("window", how=s["how"], **({"what": what} if what else {}))
        elif do in ("volume", "brightness"):
            to, by = _int(s.get("to"), 0, 100), _int(s.get("by"), -100, 100)
            r = _s(do, to=to) if to is not None else _s(do, by=by) if by else None
        elif do == "mute":
            r = _s("mute", on=s.get("on") is not False)
        elif do == "media" and s.get("key") in ("play pause", "next track", "previous track"):
            r = _s("media", key=s["key"])
        elif do == "keys" and (c := _combo(str(s.get("combo") or ""))):
            r = _s("keys", combo=c, times=_int(s.get("times"), 1, 20, 1))
        elif do == "type" and str(s.get("text") or "").strip():
            r = _s("type", text=str(s["text"])[:4000])
        elif do == "click" and str(s.get("name") or "").strip():
            r = _s("click", name=str(s["name"]).strip()[:60], **({"times": 2} if s.get("times") == 2 else {}), **({"button": "right"} if s.get("button") == "right" else {}))
        elif do == "scroll" and s.get("dir") in ("up", "down"):
            r = _s("scroll", dir=s["dir"], amount=_int(s.get("amount"), 1, 40, 8))
        elif do == "search" and str(s.get("q") or "").strip():
            r = _s("search", q=str(s["q"]).strip()[:200], where=_where(s.get("where")))
        elif do in ("screenshot", "dictate", "help", "voice access"):
            r = _s(do)
        elif do == "power" and s.get("how") in POWER:
            r = _s("power", how=s["how"])
        elif do == "tell" and what in ("time", "date", "battery"):
            r = _s("tell", what=what)
        elif do == "remind":
            try:
                at = datetime.datetime.fromisoformat(str(s.get("at")))
                at = at if at.tzinfo else at.replace(tzinfo=now().tzinfo)
                if at > now():
                    r = _s("remind", text=str(s.get("text") or "")[:200], at=at.isoformat(), kind=s.get("kind") if s.get("kind") in ("timer", "alarm") else "reminder")
            except ValueError:
                pass
        elif do == "reminders" and s.get("op") in ("list", "cancel"):
            r = _s("reminders", op=s["op"])
        if not r:
            log.info("Танихгүй алхам: %s", do)
            break
        out.append(r)
    return out


def risky(steps):
    """Хийхээс өмнө “yes” хүлээх шалтгаан (асуулт) эсвэл ""."""
    for s in steps:
        if s["do"] == "power" and s["how"] in ("shutdown", "restart", "sign out", "sleep"):
            return {"shutdown": L("Компьютерийг унтраах уу?", "Shut down the computer?"), "restart": L("Компьютерийг дахин асаах уу?", "Restart the computer?"),
                    "sign out": L("Windows-оос гарах уу? Хадгалаагүй зүйл алдагдаж магадгүй.", "Sign out of Windows? Unsaved work may be lost."),
                    "sleep": L("Компьютерийг унтуулах уу?", "Put the computer to sleep?")}[s["how"]]
        if s["do"] == "close" and s.get("what") == "*":
            return L("Бүх цонхыг хаах уу?", "Close all the windows?")
        if s["do"] == "click" and RISKY.search(s["name"]):
            return L(f"“{s['name']}” товчийг дарах уу?", f"Click “{s['name']}”?")
    return ""


def learnable(steps):
    """Хоолойгоор нь сурч, дараа нь интернэтгүй шууд хийж болох тушаал: нэг алхамтай, чөлөөт текстгүй, “yes” шаарддаггүй."""
    return bool(steps) and len(steps) == 1 and not risky(steps) and steps[0].get("combo") != "delete" and (
        steps[0]["do"] in ("open", "close", "switch", "window", "volume", "mute", "brightness", "media", "keys", "scroll", "screenshot", "tell", "control", "dictate", "help")
        or steps[0] == {"do": "power", "how": "lock"})


def describe(steps, en=None):
    """Алхмуудыг энгийн өгүүлбэрээр (баталгаажуулах, журнал, English coach)."""
    en = EN() if en is None else en
    out = []
    if len(steps) > 1 and {s["do"] for s in steps} in ({"open"}, {"close"}) and all(s.get("what") for s in steps):
        names = [s["what"] for s in steps]                                          # “Open Word and Excel”
        w = ", ".join(names[:-1]) + (" and " if en else ", ") + names[-1]
        return f"{steps[0]['do'].capitalize()} {w}" if en else f"{w} {'нээх' if steps[0]['do'] == 'open' else 'хаах'}"
    for s in steps:
        w = s.get("what") or ""
        e, m = {
            "open": (f"open {w}", f"{w} нээх"), "close": ("close all windows" if w == "*" else f"close {w or 'this window'}", "бүх цонхыг хаах" if w == "*" else f"{w or 'цонхыг'} хаах"),
            "switch": (f"switch to {w}" if w else "switch windows", f"{w or 'өөр цонх'} руу шилжих"),
            "window": ({"desktop": "show the desktop", "left": f"put {w or 'the window'} on the left", "right": f"put {w or 'the window'} on the right"}.get(s.get("how"), f"{s.get('how')} {w or 'the window'}"),
                       {"desktop": "ажлын талбарыг харуулах", "left": f"{w or 'цонхыг'} зүүн талд", "right": f"{w or 'цонхыг'} баруун талд", "minimize": "цонхыг жижигрүүлэх",
                        "maximize": "цонхыг томруулах", "restore": "цонхны хэмжээг буцаах"}.get(s.get("how"), "")),
            "volume": (f"set the volume to {s['to']}" if s.get("to") is not None else f"turn the volume {'up' if s.get('by', 0) > 0 else 'down'}",
                       f"дууг {s['to']}% болгох" if s.get("to") is not None else f"дууг {'чангалах' if s.get('by', 0) > 0 else 'багасгах'}"),
            "brightness": (f"set the brightness to {s['to']}" if s.get("to") is not None else f"make the screen {'brighter' if s.get('by', 0) > 0 else 'darker'}", "дэлгэцийн гэрлийг өөрчлөх"),
            "mute": (("mute" if s.get("on") else "unmute") + " the sound", "дууг " + ("хаах" if s.get("on") else "нээх")),
            "media": ({"play pause": "play or pause the music", "next track": "play the next song", "previous track": "play the previous song"}.get(s.get("key"), ""), "хөгжим, видео удирдах"),
            "keys": (f"press {(s.get('combo') or '').replace('+', ' + ')}", f"{(s.get('combo') or '')} дарах"), "type": ("type the text", "бичвэр бичих"),
            "click": (f"click “{s.get('name')}”", f"“{s.get('name')}” дарах"), "scroll": (f"scroll {s.get('dir')}", f"{'доош' if s.get('dir') == 'down' else 'дээш'} гүйлгэх"),
            "search": (f"search {({'youtube': 'YouTube', 'wikipedia': 'Wikipedia', 'maps': 'Google Maps', 'drive': 'Google Drive', 'images': 'Google Images'}.get(_where(s.get('where')), 'Google'))} for “{s.get('q')}”", f"“{s.get('q')}” хайх"), "screenshot": ("take a screenshot", "дэлгэцийн зураг авах"),
            "power": ({"lock": "lock the computer", "cancel": "cancel the shutdown", "sleep": "put the computer to sleep", "sign out": "sign out"}.get(s.get("how"), f"{s.get('how')} the computer".replace("shutdown", "shut down")),
                      {"lock": "компьютерийг түгжих", "shutdown": "компьютерийг унтраах", "restart": "компьютерийг дахин асаах", "sleep": "компьютерийг унтуулах", "sign out": "Windows-оос гарах", "cancel": "унтраахыг болиулах"}.get(s.get("how"), "")),
            "remind": (("set a timer" if s.get("kind") == "timer" else f"set an alarm for {reminders.clock(s['at'])}" if s.get("kind") == "alarm" else f"remind me to {s.get('text')}") if s["do"] == "remind" else "", "сануулга тавих"),
            "reminders": ("show my reminders" if s.get("op") == "list" else "cancel my reminders", "сануулгууд"), "tell": (f"tell me the {w}", {"time": "цаг", "date": "огноо"}.get(w, "батарей")),
            "dictate": ("start dictation", "хэлснийг бичих"), "control": ("keep listening" if s.get("on") else "stop listening", "тасралтгүй сонсох" if s.get("on") else "сонсохоо болих"),
            "help": ("tell me what you can do", "юу чадахыг хэлэх"), "voice access": ("open Voice Access", "Voice Access нээх"), "file": ("open the file", "файл нээх"),
        }.get(s["do"], (s["do"], s["do"]))
        out.append(e if en else m)
    if not out:
        return ""
    t = (", ".join(out[:-1]) + (" and " if en else ", ") + out[-1]) if len(out) > 1 else out[0]
    return t[0].upper() + t[1:]


# ======================= Гүйцэтгэх =======================
def _log(title, detail="", undo=None):
    from . import journal
    journal.add("pc", title, detail, undo=undo, who="Та")


def _active():
    win = winctl.active()
    if not win:
        raise PcError(L("Нээлттэй цонх алга.", "There is no open window."))
    return win


def _to_front(win):
    if not winctl.focus(win.hwnd):
        raise PcError(L(f"Windows “{win.title[:40]}” цонх руу шилжүүлсэнгүй. Нэг удаа дээр нь дарна уу.",
                        f"Windows did not let me switch to “{win.title[:40]}”. Please click on it once."))
    return win


def _writable(win):
    if is_terminal(win):
        raise PcError(L("Аюулгүй байдлын үүднээс командын цонхонд би бичдэггүй.", "For safety, I don't type in command windows."))
    return win


def _wait_window(before, name, seconds=9):
    """Шинээр нээсэн программын цонхыг хүлээнэ — дараагийн алхам түүн дээр ажиллана."""
    end, words = time.time() + seconds, [t for t in re.split(r"\W+", name.lower()) if len(t) > 2 and t not in ("google", "microsoft")]
    while time.time() < end:
        wins = [x for x in winctl.windows() if not x.is_ted]
        hit = next((x for x in wins if x.hwnd not in before), None)
        if not hit and wins and any(t in (wins[0].title + " " + wins[0].exe).lower() for t in words):
            hit = wins[0]                                           # байсан цонхоо урагш гаргасан
        if hit:
            time.sleep(.6)
            winctl.focus(hit.hwnd)
            return hit
        time.sleep(.25)
    return None


def _settle(before, name, more):
    """Дараагийн алхам байвал цонхыг нь хүлээнэ. Үгүй бол цаана нь хүлээж байгаад урагш гаргана (Windows заримдаа ард нээдэг)."""
    if more:
        _wait_window(before, name)
    else:
        threading.Thread(target=_wait_window, args=(before, name, 6), daemon=True).start()


def _do_open(s, more):
    r = resolve(s["what"], .7)
    if not r:
        raise PcError(L(f"“{s['what']}” энэ компьютер дээр олдсонгүй.", f"I couldn't find “{s['what']}” on this computer."))
    if r["kind"] == "ted":
        from . import desktop
        desktop.open_window("/")
        return ""
    if not r["target"]:
        raise PcError(L(f"{r['name']} суугаагүй байна.", f"{r['name']} is not installed on this computer."))
    before = {x.hwnd for x in winctl.windows()}
    try:
        winctl.launch(r["target"])
    except OSError:
        raise PcError(L(f"{r['name']} нээгдсэнгүй.", f"I couldn't open {r['name']}. It may not be installed.")) from None
    _log(f"{r['name']} нээсэн")
    _settle(before, r["name"], more)
    return ""


def _do_close(s, more):
    if s.get("what") == "*":
        wins = [x for x in winctl.windows() if not x.is_ted]
        for x in wins:
            winctl.close(x.hwnd)
        _log("Бүх цонхыг хаасан", f"{len(wins)} цонх")
        return L("Хаалаа. Хадгалаагүй файл байвал программ нь өөрөө асууна.", "Done. If something is not saved, the program will ask you.")
    if s.get("what"):
        if resolve(s["what"]) and resolve(s["what"])["kind"] == "ted":
            win = next((x for x in winctl.windows() if x.is_ted), None)
        else:
            win = find_window(s["what"])
        if not win:
            raise PcError(L(f"{s['what']} нээлттэй биш байна.", f"{s['what']} is not open."))
    else:
        win = _active()
    winctl.close(win.hwnd)
    _log("Цонх хаасан", win.title[:120])
    time.sleep(.5)
    now_top = winctl.active()
    if now_top and now_top.hwnd != win.hwnd and now_top.cls == "#32770" and now_top.exe == win.exe:
        return L("Хадгалаагүй зүйл байна. Программын асуултад хариулна уу.", "Something is not saved. The program is asking you what to do.")
    return ""


def _do_switch(s, more):
    if not s.get("what"):
        wins = [x for x in winctl.windows() if not x.is_ted]
        if len(wins) < 2:
            raise PcError(L("Өөр нээлттэй цонх алга.", "There is no other open window."))
        _to_front(wins[1])
        return ""
    win = find_window(s["what"])
    if win:
        _to_front(win)
        return ""
    if resolve(s["what"], .7):
        return _do_open(s, more)
    raise PcError(L(f"“{s['what']}” нэртэй цонх нээлттэй биш байна.", f"I can't see an open window called “{s['what']}”."))


def _do_window(s, more):
    if s["how"] == "desktop":
        winctl.press("win+d")
        return ""
    win = find_window(s["what"]) if s.get("what") else _active()
    if not win:
        _do_open(s, True)
        win = _active()
    if s["how"] in ("left", "right"):
        winctl.focus(win.hwnd)
        winctl.snap(win.hwnd, s["how"])
    else:
        winctl.show(win.hwnd, s["how"])
    return ""


def _do_volume(s, more):
    winctl.volume(s.get("to"), s.get("by"))
    return ""


def _do_mute(s, more):
    winctl.mute(s["on"])
    return ""


def _do_brightness(s, more):
    if winctl.brightness(s.get("by"), s.get("to")) is None:
        raise PcError(L("Энэ дэлгэцийн гэрлийг программаар өөрчлөх боломжгүй. Дэлгэц дээрх товчоор өөрчилнө үү.", "This screen can't be changed from here. Please use the buttons on the monitor."))
    return ""


def _do_media(s, more):
    winctl.press(s["key"])
    return ""


def _do_keys(s, more):
    combo = s["combo"]
    if combo == "win":
        winctl.press("win")
        return ""
    if combo in BLOCKED_KEYS:
        raise PcError(L("Аюулгүй байдлын үүднээс би энэ товчийг дардаггүй.", "For safety, I don't press that key."))
    if combo == "win+l":
        winctl.lock()
        return ""
    if combo == "alt+f4":
        return _do_close({"do": "close"}, more)
    if combo.startswith("win"):
        winctl.press(combo)
        return ""
    win = _to_front(_writable(_active()))
    if combo == "newline":
        winctl.press("shift+enter" if is_chat(win) or win.exe in BROWSERS else "enter")
        return ""
    if is_chat(win) and (combo.endswith("enter") or combo in ("space", "alt+s")):
        raise PcError(L("Мэйл, чатыг би илгээдэггүй. Та өөрөө Send дарна уу.", "I don't send mail or messages. Please press Send yourself."))
    if (win.exe == "explorer.exe" or is_chat(win)) and combo in ("delete", "ctrl+d"):
        raise PcError(L("Би файл, мэйл устгадаггүй.", "I never delete files or mail."))
    winctl.press(combo, s.get("times", 1))
    return ""


def writable_title():
    """Хэлснийг бичиж эхлэхээс өмнө: хаана бичих вэ (болохгүй бол PcError)."""
    return _writable(_active()).title


def type_into_active(text):
    """Идэвхтэй цонхонд бичнэ (dictation ч үүнийг дуудна)."""
    win = _to_front(_writable(_active()))
    if winctl.password_focused():
        raise PcError(L("Энэ нууц үгийн талбар байна. Нууц үгээ өөрөө бичнэ үү.", "This is a password box. Please type your password yourself."))
    winctl.type_text(text, "shift+enter" if is_chat(win) or win.exe in BROWSERS else "enter")
    return win


def _do_type(s, more):
    win = type_into_active(s["text"])
    _log("Бичсэн", f"{len(s['text'])} тэмдэгт → {win.title[:80]}")         # агуулгыг журналд хадгалахгүй
    return ""


def _do_click(s, more):
    win = _writable(_active())
    if is_chat(win) and SENDY.search(s["name"]):
        raise PcError(L("Мэйл, чатыг би илгээдэггүй. Та өөрөө Send дарна уу.", "I don't send mail or messages. Please press Send yourself."))
    _to_front(win)
    hit = winctl.click_name(win.hwnd, s["name"], s.get("times", 1), s.get("button", "left"))
    if not hit:
        raise PcError(L(f"Дэлгэц дээр “{s['name']}” олдсонгүй.", f"I can't see “{s['name']}” in this window."))
    _log("Дарсан", f"“{hit[:60]}” · {win.title[:80]}")
    if more:
        time.sleep(.5)
    return ""


def _do_scroll(s, more):
    _to_front(_active())
    winctl.scroll(s.get("amount", 8) * (1 if s["dir"] == "up" else -1))
    return ""


def _do_search(s, more):
    before = {x.hwnd for x in winctl.windows()}
    winctl.launch(SEARCH[_where(s.get("where"))] + urllib.parse.quote_plus(s["q"]))
    _log("Интернэтээс хайсан", s["q"][:120])
    _settle(before, "google", more)
    return ""


def _do_screenshot(s, more):
    folder = os.path.join(os.path.expanduser("~"), "Pictures", "TED")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"Screenshot {now():%Y-%m-%d %H-%M-%S}.png")
    winctl.screenshot(path)
    _log("Дэлгэцийн зураг авсан", path)
    LAST_FILES[:] = [path]
    return L("Дэлгэцийн зургийг Pictures, TED хавтаст хадгаллаа.", "I saved the screenshot in Pictures, in the TED folder.")


def _do_power(s, more):
    how = s["how"]
    if how != "cancel":
        _log({"lock": "Компьютерийг түгжсэн", "sleep": "Компьютерийг унтуулсан", "shutdown": "Компьютерийг унтраасан", "restart": "Компьютерийг дахин асаасан", "sign out": "Windows-оос гарсан"}[how])
    if how == "lock":
        winctl.lock()
    elif how == "sleep":
        threading.Timer(3, winctl.sleep).start()
        return L("Сайхан амраарай.", "Good night, Sir.")
    else:
        winctl.shutdown(how)
        if how == "shutdown":
            return L("30 секундийн дараа унтарна. Болих бол “cancel shutdown” гэж хэлээрэй.", "The computer will shut down in 30 seconds. Say “cancel shutdown” to stop it.")
        if how == "restart":
            return L("30 секундийн дараа дахин асна. Болих бол “cancel shutdown” гэж хэлээрэй.", "The computer will restart in 30 seconds. Say “cancel shutdown” to stop it.")
        if how == "cancel":
            return L("Унтраахыг болиулсан.", "Okay, the shutdown is cancelled.")
    return ""


def _do_tell(s, more):
    n = now()
    if s["what"] == "time":
        return L(f"{n:%H:%M} болж байна.", f"It's {n.strftime('%I:%M %p').lstrip('0')}.")
    if s["what"] == "date":
        days = ["Даваа", "Мягмар", "Лхагва", "Пүрэв", "Баасан", "Бямба", "Ням"]
        return L(f"Өнөөдөр {n.month} сарын {n.day}, {days[n.weekday()]} гараг.", f"Today is {n:%A}, {n:%B} {n.day}.")
    b = winctl.battery() if winctl.IS_WIN else None
    if not b:
        return L("Энэ компьютерт батарей алга.", "This computer has no battery.")
    return L(f"Батарей {b[0]}%{', цэнэглэж байна' if b[1] else ''}.", f"The battery is at {b[0]} percent{' and charging' if b[1] else ''}.")


def _do_remind(s, more):
    rid = reminders.add(s.get("text", ""), datetime.datetime.fromisoformat(s["at"]), s.get("kind", "reminder"))
    _log({"timer": "Таймер тавьсан", "alarm": "Сэрүүлэг тавьсан"}.get(s.get("kind"), "Сануулга тавьсан"), f"{reminders.clock(s['at'])} {s.get('text', '')}".strip(), undo={"type": "reminder", "id": rid})
    at = reminders.clock(s["at"])
    if s.get("kind") == "timer":
        secs = round((datetime.datetime.fromisoformat(s["at"]) - now()).total_seconds())
        d = (f"{round(secs / 60)} minute{'s' if round(secs / 60) != 1 else ''}", f"{round(secs / 60)} минут") if secs >= 60 else (f"{secs} seconds", f"{secs} секунд")
        return L(f"За, {d[1]}ын таймер эхэллээ.", f"Okay, {d[0]}, starting now.")
    if s.get("kind") == "alarm":
        return L(f"За, {at}-д дуугарна.", f"Okay, the alarm is set for {at}.")
    if not s.get("text"):
        return L(f"За, {at}-д сануулна.", f"Okay, I'll remind you {'' if at[0].isalpha() else 'at '}{at}.")
    return L(f"За, {at}-д сануулна: {s['text']}", f"Okay, I'll remind you {'' if at[0].isalpha() else 'at '}{at}: {s['text'].rstrip('.')}.")


def _do_reminders(s, more):
    rows = reminders.active()
    if s["op"] == "cancel":
        for r in rows:
            reminders.set_status(r["id"], "off")
        return L(f"{len(rows)} сануулгыг цуцаллаа." if rows else "Сануулга алга.", f"Okay, I cancelled {len(rows)} reminder{'s' if len(rows) != 1 else ''}." if rows else "You have no reminders.")
    if not rows:
        return L("Сануулга алга.", "You have no reminders.")
    kinds = {"timer": L("таймер", "a timer"), "alarm": L("сэрүүлэг", "an alarm")}
    return "; ".join(f"{r['text'] or kinds.get(r['kind'], '')} — {reminders.clock(r['at'])}" for r in rows[:5]) + "."


def _do_file(s, more):
    from . import files
    if not LAST_FILES:
        raise PcError(L("Аль файлыг? Эхлээд хайгаад өгье.", "Which file? Ask me to find it first."))
    try:
        p = LAST_FILES[s.get("n", 0)]
    except IndexError:
        raise PcError(L(f"Зөвхөн {len(LAST_FILES)} файл олдсон.", f"I only found {len(LAST_FILES)} file{'s' if len(LAST_FILES) != 1 else ''}.")) from None
    if os.path.splitext(p)[1].lower() in files.DANGEROUS_ATTACH or not os.path.isfile(p):
        raise PcError(L("Энэ файлыг нээж чадахгүй.", "I can't open this file."))
    before = {x.hwnd for x in winctl.windows()}
    winctl.launch(p)
    _log("Файл нээсэн", p)
    _settle(before, os.path.basename(p), more)
    return ""


def _do_voice_access(s, more):
    try:
        winctl.launch("voiceaccess.exe")
    except OSError:
        raise PcError(L("Voice Access зөвхөн Windows 11 дээр бий.", "Voice Access is only in Windows 11.")) from None
    return L("Voice Access нээгдлээ.", "Voice Access is open.")


def _do_help(s, more):
    return L("Би программ, сайт нээж хаана, цонх зөөнө, дууг тохируулна, таны өмнөөс бичнэ, товч дарна, интернэтээс хайна, сануулга тавина. Жишээ: “хром нээ”, “дууг 40 болго”, “20 минутын дараа хуралтай гэж сануул”.",
             "I can open and close programs and websites, move windows, change the volume, type for you, click buttons, search the web, and remind you of things. "
             "Try “open Word and Chrome”, “volume forty”, “click Save”, or “remind me at three to call the ministry”.")


ACT = {"open": _do_open, "close": _do_close, "switch": _do_switch, "window": _do_window, "volume": _do_volume, "mute": _do_mute, "brightness": _do_brightness,
       "media": _do_media, "keys": _do_keys, "type": _do_type, "click": _do_click, "scroll": _do_scroll, "search": _do_search, "screenshot": _do_screenshot,
       "power": _do_power, "tell": _do_tell, "remind": _do_remind, "reminders": _do_reminders, "file": _do_file, "voice access": _do_voice_access, "help": _do_help}
ANYWHERE = {"tell", "remind", "reminders", "help"}         # Windows-д хүрэхгүй
VOICE_ONLY = {"dictate", "control"}                        # микрофоны горим — wake.py хариуцна
TELEGRAM = {"tell", "remind", "reminders", "help"}         # утаснаас: эдгээр + зөвхөн түгжих
_run_lock = threading.Lock()


def run(steps):
    """Алхмуудыг дараалан хийнэ. → {"ok", "say", "quiet", "mode"}. quiet: дуугаар хариулах шаардлагагүй (богино дохио хангалттай)."""
    said, mode = [], ""
    with _run_lock:
        for i, s in enumerate(steps):
            if s["do"] in VOICE_ONLY:
                mode = "dictate" if s["do"] == "dictate" else "control" if s["on"] else "stop"
                continue
            if s["do"] not in ANYWHERE and (DEMO or not winctl.IS_WIN):
                said.append(L("(демо: жинхэнэ үйлдэл хийгээгүй)", "(demo: nothing was really done)") if DEMO else L("Энэ зөвхөн Windows дээр ажиллана.", "This only works on Windows."))
                if DEMO:
                    continue
                return {"ok": False, "say": said[-1], "quiet": False, "mode": ""}
            try:
                r = ACT[s["do"]](s, i + 1 < len(steps))
            except PcError as e:
                return {"ok": False, "say": str(e), "quiet": False, "mode": ""}
            except Exception as e:
                log.exception("Компьютер удирдах: %s", s["do"])
                return {"ok": False, "say": L(f"Болсонгүй: {describe([s])}.", f"Sorry, I couldn't {describe([s])[0].lower() + describe([s])[1:]}."), "quiet": False, "mode": "", "error": str(e)}
            if r:
                said.append(r)
            if i + 1 < len(steps):
                time.sleep(.15)
    return {"ok": True, "say": " ".join(dict.fromkeys(said)), "quiet": not said, "mode": mode}


# ======================= Төлөвлөх (talk.plan дуудна) =======================
_waiting = {}            # id -> (steps, хугацаа): “Yes” хүлээж буй алхмууд. Браузер алхам өөрөө илгээж чадахгүй, зөвхөн id


def hold(steps):
    for k in [k for k, v in _waiting.items() if time.time() - v[1] > 180]:
        _waiting.pop(k, None)
    k = uuid.uuid4().hex[:12]
    _waiting[k] = (steps, time.time())
    return k


def take(k):
    steps, ts = _waiting.pop(k, (None, 0))
    return steps if steps and time.time() - ts <= 180 else None


def as_plan(steps, say="", via="text"):
    """Алхмууд → самбар, дуу, Telegram-д ойлгогдох хариу."""
    if via == "telegram" and not all(s["do"] in TELEGRAM or s == {"do": "power", "how": "lock"} for s in steps):
        return {"type": "answer", "say": L("Телеграмаас би зөвхөн компьютерийг түгжиж, сануулга тавьж чадна. Бусдыг компьютерийнхээ дэргэд хэлээрэй.",
                                           "From Telegram I can only lock the computer and set reminders. For anything else, please talk to me at the computer.")}
    if via != "voice" and any(s["do"] in VOICE_ONLY for s in steps):
        return {"type": "answer", "say": L("Үүнийг “Хэй Тэд” гэж дуудаад дуугаар хэлээрэй.", "Please say this one by voice: “Hey Ted”, then your command.")}
    if not enabled() and not all(s["do"] in ANYWHERE for s in steps):
        return {"type": "answer", "say": L("Компьютер удирдах нь унтраалттай байна: Систем → Quick settings.", "Computer control is turned off. You can turn it on in System, Quick settings.")}
    ask = risky(steps)
    return {"type": "pc", "steps": steps, "confirm": bool(ask), "say": ask or say or describe(steps) + "."}


def plan_local(text, via="text"):
    steps = parse(text)
    return as_plan(steps, via=via) if steps else None


def plan_ai(text, via="text", said=(), coach=False):
    """Чөлөөт тушаал → алхмууд (Gemini). Компьютер удирдах тушаал биш бол None."""
    from . import brain
    r = brain.plan_pc(text, list(said), coach, via == "voice") or {}
    steps = check_steps(r.get("steps"), text)
    if not steps:
        return None
    p = as_plan(steps, str(r.get("say") or "")[:300] if len(steps) > 1 else "", via)
    return {**p, "better": r.get("better") or "", "tip": r.get("tip") or ""}


# ======================= Дуу таних жагсаалт =======================
_SIMPLE = """close window|close this window|close the window|close it|close tab|close this tab|new tab|open a new tab|next tab|previous tab|minimize|maximize|minimize window|maximize window
minimize everything|show desktop|show the desktop|snap left|snap right|move it to the left|move it to the right|switch window|next window|volume up|volume down|louder|quieter|turn it up|turn it down
mute|unmute|play|pause|play the music|pause the music|stop the music|pause the video|play the video|next song|previous song|brighter|darker|scroll down|scroll up|scroll down a little|scroll up a little|page down|page up
scroll to the top|scroll to the bottom|go to the top|go to the bottom|go back|go forward|refresh|copy|copy this|paste|paste it here|cut|undo|undo that|redo|save|save it|save the file|select all|print|new line|new document|zoom in|zoom out
full screen|press enter|press escape|press tab|press space|press backspace|press delete|press up|press down|press left|press right|take a screenshot|lock the computer|lock my computer|shut down the computer
restart the computer|cancel shutdown|what time is it|what's the time|what's the date|what day is it|how much battery is left|start dictation|keep listening|stop listening|control mode|what can you do|stop dictation|stop dictating
what are my reminders|cancel the timer|how much time is left|open the first one|open the second one|open the third one|open it|help"""
# Загварт байхгүй үгийг ямар үгээр сонсож болох вэ
HEAR = {"viber": ("fiber", "viper"), "unmute": ("on mute", "un mute"), "chat gpt": ("chat g p t",), "powerpoint": ("power point",), "youtube": ("you tube",), "gmail": ("g mail",), "wifi": ("wi fi", "why fi")}


def phrases():
    """Дуу таних загварт өгөх бүх тушаал: {хэлэх хэлбэр: тушаал}. Суулгасан программуудын нэр орно."""
    names = [k for k in (*APPS, *SITES, *FOLDERS, *SETTINGS)] + ["file explorer", "calendar", "drive", "maps", "browser", "my downloads", "my documents", "dashboard"]
    for n, _ in winctl.apps():
        core = " ".join(re.sub(r"[^a-z0-9 ]+", " ", _VENDOR.sub(" ", n.lower())).split())
        if core and len(core.split()) <= 3 and not re.search(r"\d", core):
            names.append(core)
    out = {p: p for p in re.split(r"[|\n]", _SIMPLE)}
    for n in dict.fromkeys(names):
        for v in ("open", "close", "switch to", "go to"):
            out[f"{v} {n}"] = f"{v} {n}"
    tens = "ten twenty thirty forty fifty sixty seventy eighty ninety".split() + ["a hundred", "one hundred"]
    for t in tens + [f"{a} five" for a in tens[1:9]]:
        for p in (f"volume {t}", f"set the volume to {t}", f"volume to {t}"):
            out[p] = p
    for t in "one two three four five ten fifteen twenty thirty forty five sixty".replace("forty five", "forty-five").split():
        t = t.replace("-", " ")
        u = "minute" if t == "one" else "minutes"
        for p in (f"set a timer for {t} {u}", f"timer {t} {u}", f"{t} minute timer"):
            out[p] = p
    for p in list(out):
        for w, alts in HEAR.items():
            if re.search(rf"\b{w}\b", p):
                for a in alts:
                    out.setdefault(re.sub(rf"\b{w}\b", a, p), p)
    return out


def summary():
    """Самбарт: юу хэлж болох жишээ, сануулгууд."""
    return {"enabled": enabled(), "windows": winctl.IS_WIN, "reminders": [{**r, "when": reminders.clock(r["at"])} for r in reminders.active()]}
