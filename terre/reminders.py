"""Сануулга, таймер, сэрүүлэг: “Remind me to call the ministry at 3”, “Set a timer for 10 minutes”, “20 минутын дараа … гэж сануул”.

Цаг болоход TED дуугаар хэлж, Windows-ийн мэдэгдэл, (холбосон бол) таны Telegram bot-д гаргана. TED унтарсан байсан бол асмагц хэлнэ.
"""
import datetime
import re

from . import files
from .config import EN, now

_db, _lock = files._db, files._lock
_db.execute("""CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, at TEXT, kind TEXT, status TEXT, created TEXT)""")
_db.commit()


def L(mn, en):
    return en if EN() else mn


def add(text, at, kind="reminder"):
    """at: цагийн бүстэй datetime. → мөр."""
    with _lock:
        cur = _db.execute("INSERT INTO reminders(text,at,kind,status,created) VALUES (?,?,?,?,?)",
                          (" ".join((text or "").split())[:200], at.isoformat(), kind, "on", now().isoformat()))
        _db.commit()
        return cur.lastrowid


def active():
    with _lock:
        rows = [dict(r) for r in _db.execute("SELECT * FROM reminders WHERE status='on'")]
    return sorted(rows, key=lambda r: datetime.datetime.fromisoformat(r["at"]))


def set_status(rid, status):
    with _lock:
        _db.execute("UPDATE reminders SET status=? WHERE id=?", (status, rid))
        _db.commit()


def due():
    """Цаг нь болсон сануулгуудыг авч “done” болгоно (хоёр удаа хэлэхгүй)."""
    n = now()
    out = [r for r in active() if datetime.datetime.fromisoformat(r["at"]) <= n]
    for r in out:
        set_status(r["id"], "done")
        r["late"] = (n - datetime.datetime.fromisoformat(r["at"])).total_seconds() > 120
    return out


def clock(at):
    """3:00 PM · tomorrow at 9:00 AM · Friday at 9:00 AM."""
    d = datetime.datetime.fromisoformat(at) if isinstance(at, str) else at
    t = d.strftime("%I:%M %p").lstrip("0") if EN() else d.strftime("%H:%M")
    days = (d.date() - now().date()).days
    if days == 0:
        return t
    if days == 1:
        return L(f"маргааш {t}", f"tomorrow at {t}")
    return L(f"{d:%Y-%m-%d} {t}", (f"{d:%A} at {t}" if days < 7 else f"{d:%B} {d.day} at {t}"))


def say(r):
    """Цаг болоход хэлэх өгүүлбэр."""
    if r["kind"] == "timer":
        return L("Таймер дууслаа.", "Sir, your timer is done.") if not r["text"] else L(f"Таймер дууслаа: {r['text']}", f"Sir, your timer is done: {r['text']}")
    if r["kind"] == "alarm" and not r["text"]:
        return L(f"Цаг {clock(r['at'])} боллоо.", f"Sir, it's {clock(r['at'])}.")
    if not r["text"]:
        return L("Сануулга: цаг боллоо.", "Sir, you asked me to remind you now.")
    late = L(f" ({clock(r['at'])}-д сануулах ёстой байсан)", f" This was for {clock(r['at'])}.") if r.get("late") else ""
    return L(f"Сануулга: {r['text']}{late}", f"Sir, a reminder: {r['text'].rstrip('.')}.{late}")


# ======================= Хугацаа ойлгох =======================
_EN = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                  "seventeen eighteen nineteen".split())}
_EN.update({w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}, a=1, an=1, hundred=100)
_MN = {"нэг": 1, "хоёр": 2, "гурав": 3, "гурван": 3, "дөрөв": 4, "дөрвөн": 4, "тав": 5, "таван": 5, "зургаа": 6, "зургаан": 6, "долоо": 7,
       "долоон": 7, "найм": 8, "найман": 8, "ес": 9, "есөн": 9, "арав": 10, "арван": 10, "хорь": 20, "хорин": 20, "гуч": 30, "гучин": 30,
       "дөч": 40, "дөчин": 40, "тавь": 50, "тавин": 50, "жар": 60, "жаран": 60, "дал": 70, "далан": 70, "ная": 80, "наян": 80, "ер": 90,
       "ерэн": 90, "зуу": 100, "зуун": 100}


def number(s):
    """“40”, “40%”, “forty five”, “дөчин тав”, “half” → тоо, эсвэл None."""
    s = re.sub(r"\s*(%|percent|per cent|хувь|процент)$", "", (s or "").strip().lower())
    if re.fullmatch(r"\d{1,4}", s):
        return int(s)
    if s in ("half", "a half", "хагас", "тал"):
        return 50
    toks = s.replace("-", " ").split()
    vals = [_EN.get(t, _MN.get(t)) for t in toks]
    if not toks or None in vals or len(vals) > 3:
        return None
    if len(vals) == 1:
        return vals[0]
    if vals[-1] == 100 and vals[0] < 10:
        return vals[0] * 100
    return vals[0] + vals[1] if len(vals) == 2 and vals[0] >= 20 and vals[0] % 10 == 0 and 0 < vals[1] < 10 else (
        vals[0] + vals[1] if len(vals) == 2 and vals[0] == 10 and 0 < vals[1] < 10 else None)


_UNIT = {"second": 1, "sec": 1, "секунд": 1, "minute": 60, "min": 60, "минут": 60, "hour": 3600, "цаг": 3600, "day": 86400, "өдөр": 86400, "хоног": 86400}


def duration(s):
    """“10 minutes”, “an hour”, “half an hour”, “an hour and a half”, “10 минут” → секунд эсвэл None."""
    s = " ".join((s or "").lower().split())
    if s in ("half an hour", "half hour", "хагас цаг"):
        return 1800
    if s in ("an hour and a half", "one and a half hours", "1.5 hours", "нэг цаг хагас", "цаг хагас"):
        return 5400
    m = re.fullmatch(r"(.+?)[\s-]+(second|sec|minute|min|hour|day|секунд|минут|цаг|өдөр|хоног)\S*(?:\s+(?:and\s+)?(.+?)[\s-]+(second|sec|minute|min|секунд|минут)\S*)?", s)
    if not m:
        return None
    a, b = number(m[1]), number(m[3]) if m[3] else 0
    if a is None or b is None:
        return None
    total = a * _UNIT[m[2]] + (b * _UNIT[m[4]] if m[4] else 0)
    return total if 0 < total <= 86400 * 366 else None


def when(s, morning=False):
    """“3 pm”, “at 3:30”, “three thirty”, “tomorrow at 9”, “noon”, “15:00 цагт”, “маргааш 9 цагт” → datetime (ирээдүйд) эсвэл None."""
    s = " ".join((s or "").lower().replace(".", "").split())
    s = re.sub(r"\bo'?clock\b", "", s)
    n, day = now(), None
    m = re.match(r"^(today|tomorrow|tonight|өнөөдөр|маргааш|нөгөөдөр)\b\s*(.*)$", s) or re.match(r"^(.*?)\s*\b(today|tomorrow|tonight|this evening|this afternoon)$", s)
    evening = False
    if m:
        word, s = (m[1], m[2]) if m.re.pattern.startswith("^(today") else (m[2], m[1])
        day = {"tomorrow": 1, "маргааш": 1, "нөгөөдөр": 2}.get(word, 0)
        evening = word in ("tonight", "this evening", "this afternoon")
    s = re.sub(r"^(at|by|around|on)\s+", "", s.strip()).strip()
    if m := re.match(r"^(өглөөний|өглөө|үдээс хойш|өдөр|оройн|орой|шөнө)\s+", s):
        morning, evening = m[1].startswith("өглөө"), evening or not m[1].startswith(("өглөө", "шөнө"))
        s = s[m.end():]
    s = re.sub(r"\s*(цагт|цагаас|цаг)$", "", s).strip()
    pm = None
    m = re.search(r"\s*\b(am|a m|pm|p m|in the (morning|afternoon|evening))$", s)
    if m:
        pm = not (m[1].startswith("a") or m[2] == "morning")
        s = s[:m.start()].strip()
    if s in ("noon", "midday", "үд"):
        h, mi, pm = 12, 0, True
    elif re.fullmatch(r"\d{1,2}[:\s]\d{2}", s):
        h, mi = (int(x) for x in re.split(r"[:\s]", s))
    elif m := re.fullmatch(r"half past (.+)", s):
        h, mi = number(m[1]), 30
    elif m := re.fullmatch(r"(?:a )?quarter (past|to) (.+)", s):
        h, mi = number(m[2]), 15
        if h and m[1] == "to":
            h, mi = h - 1 or 12, 45
    elif m := re.fullmatch(r"(.+?) цаг(?:ийн)? (.+?) минут\S*", s):
        h, mi = number(m[1]), number(m[2])
    else:
        h, mi = number(s), 0
        parts = s.split()
        if h is None and len(parts) in (2, 3):                       # “three thirty”, “four forty five”
            h, mi = number(parts[0]), number(" ".join(parts[1:]))
    if h is None or mi is None or not (0 <= h < 24 and 0 <= mi < 60):
        return None
    guess = pm is None and 1 <= h <= 12
    if guess and morning and 4 <= h <= 11:                           # “өглөө 7 цагт”, “alarm for 7”: оройн 7 биш
        guess, pm = False, False
    if pm is not None and 1 <= h <= 12:
        h = h % 12 + (12 if pm else 0)
    elif guess and (evening or 1 <= h <= 6):                         # “at 3” = 15:00 (шөнийн 3 биш)
        h = h % 12 + 12
    d = n.replace(hour=h, minute=mi, second=0, microsecond=0) + datetime.timedelta(days=day or 0)
    if d <= n and day is None:
        half = d + datetime.timedelta(hours=12)
        d = half if guess and h < 12 and half > n else d + datetime.timedelta(days=1)
    return d if d > n else None
