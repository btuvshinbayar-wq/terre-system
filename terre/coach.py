"""English coach — эзний өдөр тутмын ажлын англи хэлийг TED-тэй ярих явцад нь сайжруулна.

- Засвар: англиар алдаатай хэлбэл илүү байгалийн хувилбарыг, монголоор хэлбэл англиар яаж хэлэхийг харуулна. Тушаал ойлгох
  Gemini дуудлагатай ХАМТ ирдэг тул нэмэлт дуудлага байхгүй (brain.plan_command → better, tip).
- Өдрийн 3 хэллэг: phrases.json (60 хэллэг) — интернэт, токен хэрэггүй.
- Дасгал: таны өөрийн засагдсан өгүүлбэр болон хэллэгүүдийг мартахаас өмнө дахин асууна (1, 2, 4, 8, 16, 30 хоног).
- 7 хоногийн ахиц. Бүгд зөвхөн энэ компьютерт хадгалагдана.
"""
import datetime
import difflib
import json
import pathlib
import re

from . import files
from .config import CFG, EN, now

_db, _lock = files._db, files._lock
_db.execute("CREATE TABLE IF NOT EXISTS coach_said(id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, lang TEXT, via TEXT, fixed INTEGER)")
_db.execute("""CREATE TABLE IF NOT EXISTS coach_cards(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, lang TEXT, front TEXT, back TEXT,
    tip TEXT, key TEXT UNIQUE, box INTEGER, due TEXT, asked TEXT, right_n INTEGER, wrong_n INTEGER, created TEXT)""")
_db.execute("CREATE TABLE IF NOT EXISTS coach_done(day TEXT, card INTEGER, ok INTEGER)")
_db.commit()
STEPS = (1, 2, 4, 8, 16, 30)            # зөв хариулах тоолонд дараагийн асуулт хүртэлх хоног
PER_DAY = 3
MAX_MINE = 200


def enabled():
    return EN() and (CFG.get("coach") or {}).get("enabled", True) is not False


def _today():
    return now().date().isoformat()


def language(text):
    cyr = len(re.findall(r"[а-яёөү]", text or "", re.I))
    return "mn" if cyr > len(re.findall(r"[a-z]", text or "", re.I)) else "en"


# ---------------- Харьцуулах ----------------
_SHORT = {"can't": "can not", "cannot": "can not", "won't": "will not", "let's": "let us", "o'clock": "oclock"}
_ENDS = (("n't", " not"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("'d", " would"), ("'m", " am"))


def words(text):
    """Харьцуулахад бэлэн үгс: том жижиг үсэг, цэг таслал, товчилсон хэлбэрийн ялгааг арилгана."""
    out = []
    for w in re.findall(r"[a-z0-9']+", (text or "").lower().replace("’", "'").replace("‘", "'")):
        w = w.strip("'")
        if w in _SHORT:
            w = _SHORT[w]
        else:
            for a, b in _ENDS:
                if w.endswith(a) and len(w) > len(a):
                    w = w[:-len(a)] + b
                    break
            else:
                if w in ("it's", "that's", "what's", "there's", "he's", "she's", "who's", "where's", "how's"):
                    w = w[:-2] + " is"
        out += w.split()
    return out


# ---------------- Засвар ----------------
def record(text, better="", tip="", via="text"):
    """Хэлсэн өгүүлбэрийг тоолж, засвар байвал карт болгоно. → {"lang", "better", "tip"} эсвэл None."""
    if not enabled() or not (text or "").strip():
        return None
    lang, better, tip = language(text), " ".join((better or "").split())[:300], " ".join((tip or "").split())[:160]
    # Зөвхөн том үсэг, цэг таслалын ялгаа бол засвар биш; кирилл "засвар" бол буруу хариу
    fix = bool(better) and language(better) == "en" and words(better) != words(text) and len(words(better)) >= 2
    with _lock:
        _db.execute("INSERT INTO coach_said(day,lang,via,fixed) VALUES (?,?,?,?)", (_today(), lang, via, int(fix and lang == "en")))
        if fix:
            _card("mine", lang, text.strip()[:300], better, tip)
            _db.execute("DELETE FROM coach_cards WHERE kind='mine' AND id NOT IN (SELECT id FROM coach_cards WHERE kind='mine' ORDER BY id DESC LIMIT ?)",
                        (MAX_MINE,))
        _db.commit()
    return {"lang": lang, "better": better, "tip": tip} if fix else None


def _card(kind, lang, front, back, tip):
    """Ижил зөв хувилбартай карт байвал шинээр нэмэхгүй (_lock дотор дуудна)."""
    _db.execute("INSERT OR IGNORE INTO coach_cards(kind,lang,front,back,tip,key,box,due,asked,right_n,wrong_n,created) VALUES (?,?,?,?,?,?,0,?,'',0,0,?)",
                (kind, lang, front, back, tip, " ".join(words(back)), _today(), now().isoformat()))


def mine(limit=30):
    with _lock:
        return [dict(r) for r in _db.execute("SELECT id,lang,front,back,tip,created FROM coach_cards WHERE kind='mine' ORDER BY id DESC LIMIT ?", (limit,))]


def forget(cid):
    with _lock:
        _db.execute("DELETE FROM coach_cards WHERE id=?", (cid,))
        _db.commit()


# ---------------- Өдрийн хэллэг ----------------
def bank():
    return json.loads((pathlib.Path(__file__).with_name("phrases.json")).read_text(encoding="utf-8"))


def today(day=None):
    """Өнөөдрийн 3 хэллэг (өдөр бүр өөр, 20 хоногт бүгд нэг тойрно). Анх харах үед дасгалд нэмнэ."""
    d, b = day or now().date(), bank()
    k = (d.toordinal() * PER_DAY) % len(b)
    out = [b[(k + i) % len(b)] for i in range(PER_DAY)]
    with _lock:
        for p in out:
            _card("phrase", "mn", p["mn"], p["en"], p["tip"])
        _db.commit()
    return out


# ---------------- Дасгал ----------------
def _due(limit=10):
    with _lock:
        return [dict(r) for r in _db.execute(
            "SELECT * FROM coach_cards WHERE due<=? ORDER BY substr(asked,1,10)=?, asked, kind='phrase', id LIMIT ?", (_today(), _today(), limit))]


def question():
    """Дараагийн асуулт. Зөв хариуг илгээхгүй — зөвхөн шалгасны дараа."""
    d = _due(50)
    if not d:
        return {"left": 0}
    c = d[0]
    ask = "Say this in English" if c["lang"] == "mn" else "Say this in better English"
    return {"left": len(d), "id": c["id"], "ask": ask, "front": c["front"], "mine": c["kind"] == "mine",
            "hint": " ".join(w[0] + "·" * (len(w) - 1) for w in re.findall(r"[A-Za-z0-9'’]+", c["back"]))}


def _get(cid):
    with _lock:
        r = _db.execute("SELECT * FROM coach_cards WHERE id=?", (cid,)).fetchone()
    if not r:
        raise ValueError("This sentence is no longer in the list.")
    return dict(r)


def check(cid, text):
    """Хариуг компьютер дээрээ шалгана → {result: right|close|wrong, correct, words: [[үг, хэлсэн эсэх]], tip}."""
    c = _get(cid)
    a, b = words(text), words(c["back"])
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a else 0
    res = "right" if ratio >= .93 else "close" if ratio >= .7 else "wrong"
    left, marked = list(a), []
    for w in c["back"].split():                     # зөв өгүүлбэрийн аль үг дутсаныг харуулна
        need = words(w)
        ok = all(x in left for x in need)
        for x in need:
            if x in left:
                left.remove(x)
        marked.append([w, ok or not need])
    _grade(c, res == "right")
    return {"id": cid, "result": res, "correct": c["back"], "words": marked, "tip": c["tip"], "left": len(_due(50))}


def _grade(c, ok):
    box = min(c["box"] + 1, len(STEPS)) if ok else 0
    due = (now().date() + datetime.timedelta(days=STEPS[box - 1])).isoformat() if ok else _today()     # буруу бол өнөөдөр дахин
    with _lock:
        _db.execute("UPDATE coach_cards SET box=?, due=?, asked=?, right_n=right_n+?, wrong_n=wrong_n+? WHERE id=?",
                    (box, due, now().isoformat(), int(ok), int(not ok), c["id"]))
        _db.execute("INSERT INTO coach_done(day,card,ok) VALUES (?,?,?)", (_today(), c["id"], int(ok)))
        _db.commit()


def accept(cid):
    """“Миний хариулт ч зөв” — нэг санааг олон янзаар хэлж болдог тул эцсийн шийдвэр эзнийх."""
    c = _get(cid)
    with _lock:
        _db.execute("DELETE FROM coach_done WHERE rowid=(SELECT max(rowid) FROM coach_done WHERE card=? AND ok=0)", (cid,))
        _db.execute("UPDATE coach_cards SET wrong_n=max(0,wrong_n-1) WHERE id=?", (cid,))
        _db.commit()
    _grade(c, True)
    return {"left": len(_due(50))}


# ---------------- Ахиц ----------------
def week():
    days = [(now().date() - datetime.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    with _lock:
        said = {(r["day"], r["lang"]): r["n"] for r in _db.execute("SELECT day,lang,COUNT(*) n FROM coach_said WHERE day>=? GROUP BY day,lang", (days[0],))}
        fixed = _db.execute("SELECT COUNT(*) FROM coach_said WHERE day>=? AND fixed=1", (days[0],)).fetchone()[0]
        done = {r["day"]: (r["n"], r["ok"]) for r in _db.execute("SELECT day,COUNT(*) n,SUM(ok) ok FROM coach_done WHERE day>=? GROUP BY day", (days[0],))}
        active = {r[0] for r in _db.execute("SELECT day FROM coach_said WHERE lang='en' UNION SELECT day FROM coach_done")}
        learned = _db.execute("SELECT COUNT(*) FROM coach_cards WHERE box>=3").fetchone()[0]
    streak, d = 0, now().date()
    if d.isoformat() not in active:              # өнөөдөр амжаагүй байж болно — өчигдрөөс тоолно
        d -= datetime.timedelta(days=1)
    while d.isoformat() in active:
        streak, d = streak + 1, d - datetime.timedelta(days=1)
    rows = [{"day": x, "en": said.get((x, "en"), 0), "mn": said.get((x, "mn"), 0), "practised": done.get(x, (0, 0))[0]} for x in days]
    return {"days": rows, "en": sum(r["en"] for r in rows), "total": sum(r["en"] + r["mn"] for r in rows), "fixed": fixed,
            "practised": sum(v[0] for v in done.values()), "right": sum(v[1] or 0 for v in done.values()), "streak": streak, "learned": learned}


def badge():
    """Нүүр хуудсанд: өнөөдөр дасгал хийгээгүй бол хэдэн өгүүлбэр хүлээж байгаа."""
    if not enabled():
        return None
    with _lock:
        did = _db.execute("SELECT 1 FROM coach_done WHERE day=?", (_today(),)).fetchone()
    return None if did else max(PER_DAY, len(_due(50)))


def summary():
    return {"enabled": enabled(), "phrases": today(), "question": question(), "mine": mine(), "week": week()}
