"""Дуут тушаалыг компьютер дээрээ, интернэтгүйгээр таних (Vosk, англи загвар).

Дараалал (main._transcribe):
  1) command(): бүтэн бичлэг мэддэг тушаал (pc.phrases) эсвэл ТАНЫ ХООЛОЙГООР СУРСАН тушаалтай (монгол ч болно) таарвал шууд.
  2) Бусдыг Gemini буулгана (монгол, англи). Англи загвар монгол яриаг итгэлтэйгээр утгагүй англи болгодог (туршилтад 22%) тул
     түлхүүртэй үед чөлөөт англи танилтыг ашиглахгүй — зөвхөн түлхүүр эсвэл интернэтгүй үед.
Дуудах үг («Hey Ted»)-ийн загварыг дахин ашиглана (vosk-model-small-en-us, ≈40 MB).
Тохиргоо: config.yaml → voice.offline_english (true/false), voice.offline_min_confidence (0.80).
"""
import array
import difflib
import io
import json
import logging
import threading
import wave

from . import files
from .config import CFG, EN

log = logging.getLogger("terre.stt")
_model = None
_lock = threading.Lock()


def cfg():
    return CFG.get("voice") or {}


def enabled():
    return EN() and cfg().get("offline_english", True) is not False


def available():
    try:
        import vosk  # noqa: F401
        return True
    except ImportError:
        return False


_failed_at = 0.0


def model():
    """Vosk загвар (≈40 MB, анх хэрэглэхэд нэг удаа татна). Татаж чадахгүй бол 10 минут дахин оролдохгүй."""
    global _model, _failed_at
    import time
    with _lock:
        if _model is None:
            if time.time() - _failed_at < 600:
                raise RuntimeError("Vosk загвар саяхан ачаалж чадаагүй")
            import vosk
            from . import wake
            vosk.SetLogLevel(-1)
            try:
                _model = vosk.Model(str(wake._model_path()))
            except Exception:
                _failed_at = time.time()
                raise
            finally:
                if not wake.enabled() and wake.STATE.get("status") == "loading":
                    wake._set("off")
        return _model


_phr = {"ts": 0, "map": {}, "learned": {}, "grammar": ""}
UNK_MAX = .35            # тушаалын өмнө, хойно байж болох амьсгал, чимээ (сек)
# Жагсаалтаар таньсан нь чөлөөтэй таньсантай хэр төстэй байх ёстой (англи тушаал, сурсан тушаал): монгол яриаг өөр тушаал гэж андуурахаас сэргийлнэ
SAME, SAME_LEARNED = .35, .5
# Төстэй сонсогддог эсрэг хосууд: нэгийг нь л сурсан үед нөгөөг нь хэлбэл түүнтэй андуурдаг. Хоёуланг нь сурсны дараа л идэвхжинэ
PAIRS = [("Keep listening", "Stop listening"), ("Scroll up", "Scroll down"), ("Maximize the window", "Minimize the window"), ("Turn the volume up", "Turn the volume down"),
         ("Mute the sound", "Unmute the sound"), ("Play the next song", "Play the previous song")]
OPPOSITE = {a: b for p in PAIRS for a, b in (p, p[::-1])}
SAMPLES = 6              # нэг тушаалын хадгалах дээд дээж
CALLED = json.dumps(["ted", "hey ted", "[unk]"])

_db, _dlock = files._db, files._lock
_db.execute("""CREATE TABLE IF NOT EXISTS voice_learned(
    id INTEGER PRIMARY KEY AUTOINCREMENT, heard TEXT, command TEXT, meaning TEXT, created TEXT, UNIQUE(heard, meaning))""")
_db.commit()
_hit = {"ts": 0, "heard": ""}       # саяхан СУРСАН тушаалаар хийсэн (“буруу” гэвэл мартана)


def _grammar():
    """Компьютер удирдах тушаалын жагсаалт (pc.phrases) — загварт байдаг үгтэйг нь л. 10 минут тутам шинэчилнэ."""
    import time
    if time.time() - _phr["ts"] > 600:
        from . import pc
        m = model()
        known = getattr(m, "vosk_model_find_word", None)
        seen = {}

        def has(word):
            if word not in seen:
                seen[word] = not known or known(word) >= 0
            return seen[word]
        ok = {p: c for p, c in pc.phrases().items() if all(has(x) for x in p.split())}
        mine = {}
        with _dlock:
            rows = [tuple(r) for r in _db.execute("SELECT heard, command, meaning FROM voice_learned ORDER BY id")]
        meanings = {}
        for h, c, m in rows:
            meanings.setdefault(h, set()).add(m)
        have = {m for _, _, m in rows}
        for h, c, m in rows:
            if len(meanings[h]) == 1 and h not in ok and (m not in OPPOSITE or OPPOSITE[m] in have or m == "Play the next song"):
                mine[h] = c
        _phr.update(ts=time.time(), map=ok, learned=mine, grammar=json.dumps([*ok, *mine, "ted", "hey ted", "[unk]"]))
    return _phr


def _trim(wav_bytes):
    """Өмнөх, хойших чимээгүйг адилхан болгоно: нэг тушаал дандаа ижил сонсогдоход тусалдаг (чимээгүйн урт нь танилтад нөлөөлдөг)."""
    try:
        with wave.open(io.BytesIO(wav_bytes)) as w:
            rate, a = w.getframerate(), array.array("h", w.readframes(w.getnframes()))
    except (wave.Error, EOFError, TypeError, ValueError):
        return wav_bytes
    n = rate // 50
    lv = [(sum(x * x for x in a[i:i + n:4]) / max(1, len(a[i:i + n:4]))) ** .5 for i in range(0, len(a), n)]
    on = [i for i, x in enumerate(lv) if x > max(120, max(lv) * .06)]
    if not on:
        return wav_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(a[max(0, on[0] * n - rate // 4):(on[-1] + 1) * n + rate * 3 // 10].tobytes() + bytes(rate * 3 // 10 * 2))
    return buf.getvalue()


def _words(toks):
    return " ".join(t["word"] for t in toks if t["word"] != "[unk]")


# ---- Хоолой сурах: монгол тушаалыг ч интернэтгүй, шууд таних ----
def learn(wav_bytes, text):
    """Ойлгосон энгийн тушаалыг таны хоолойгоор санана: англи загварт яаж СОНСОГДСОН-ыг (бичлэгийг биш) хадгалаад, дараа нь
    жагсаалтад нэмж тулгана. → "learned" | "known" | "similar" (өөр тушаалтай адил сонсогдсон) | "" (сурах боломжгүй)."""
    from . import pc
    from .config import now
    steps = pc.parse(text)
    if not enabled() or not available() or not pc.learnable(steps):
        return ""
    meaning = pc.describe(steps, en=True)
    try:
        g, heard = _grammar(), _words(_decode(_trim(wav_bytes)))
    except Exception as e:
        log.warning("Хоолой сурах: %s", e)
        return ""
    if heard in g["map"]:
        return "known" if pc.describe(pc.parse(g["map"][heard]), en=True) == meaning else "similar"
    if len(heard) < 5:
        return ""
    with _dlock:
        rows = [r[0] for r in _db.execute("SELECT meaning FROM voice_learned WHERE heard=?", (heard,))]
        if rows:
            return "known" if meaning in rows else "similar"
        _db.execute("INSERT INTO voice_learned(heard,command,meaning,created) VALUES (?,?,?,?)", (heard, pc.clean(text), meaning, now().isoformat()))
        _db.execute("DELETE FROM voice_learned WHERE meaning=? AND id NOT IN (SELECT id FROM voice_learned WHERE meaning=? ORDER BY id DESC LIMIT ?)", (meaning, meaning, SAMPLES))
        _db.commit()
    _phr["ts"] = 0
    return "learned"


def learned():
    """Самбарт: [{meaning, command, n}]."""
    with _dlock:
        return [dict(r) for r in _db.execute("SELECT meaning, MAX(command) AS command, COUNT(*) AS n FROM voice_learned GROUP BY meaning ORDER BY MIN(id)")]


def forget(meaning=None, heard=None):
    with _dlock:
        _db.execute("DELETE FROM voice_learned WHERE meaning=?" if meaning else "DELETE FROM voice_learned WHERE heard=?", (meaning or heard,))
        _db.commit()
    _phr["ts"] = 0


def forget_last(seconds=25):
    """Сурсан тушаалыг буруу ойлгосон бол (“буруу”, “үгүй”) тэр дээжийг мартана."""
    import time
    if _hit["heard"] and time.time() - _hit["ts"] < seconds:
        forget(heard=_hit["heard"])
        _hit["heard"] = ""
        return True
    return False


def command(wav_bytes):
    """Бичлэг БҮХЛЭЭРЭЭ яг мэддэг (эсвэл таны хоолойгоор сурсан) тушаал мөн эсэх → (тушаал эсвэл "", “Ted …” гэж эхэлсэн эсэх; зөвхөн дуудсан бол "call").
    Чөлөөт танихаас хамаагүй зөв (туршилтад 98% ба 68%), мөн өөр ярианы дундаас үг шүүрэхгүй: илүү үг байвал тушаал гэж үзэхгүй."""
    if not enabled() or not wav_bytes or not available():
        return "", False
    import time
    try:
        g, wav_bytes = _grammar(), _trim(wav_bytes)
        toks = _decode(wav_bytes, g["grammar"])
    except Exception as e:
        log.warning("Тушаал таних: %s", e)
        return "", False
    unk = sum(t["end"] - t["start"] for t in toks if t["word"] == "[unk]")
    said = _words(toks)
    cmd = (g["map"].get(said) or g["learned"].get(said) or "") if unk <= UNK_MAX else ""
    if cmd and said in g["map"] and sum(float(t.get("conf", 0)) for t in toks if t["word"] != "[unk]") / len(said.split()) < .7:
        cmd = ""
    if cmd:
        free = _words(_decode(wav_bytes))
        like = [said] + [h for h, c in g["learned"].items() if c == g["learned"].get(said)]         # ижил тушаалын бусад дээж ч тооцогдоно
        if max(difflib.SequenceMatcher(None, free, x).ratio() for x in like) <= (SAME if said in g["map"] else SAME_LEARNED):
            cmd = ""
    _hit.update(ts=time.time(), heard=said if cmd and said not in g["map"] else "")
    return cmd, False if cmd else _called(wav_bytes)


def _called(wav_bytes):
    """“Ted, …” / “Тэд, …” гэж эхэлсэн эсэх (True), зөвхөн дуудаад зогссон бол "call"."""
    toks = _decode(wav_bytes, CALLED)
    if "ted" not in [t["word"] for t in toks[:3]]:
        return False
    rest = toks[[t["word"] for t in toks].index("ted") + 1:]
    return True if sum(t["end"] - t["start"] for t in rest) > .3 else "call"


def _decode(wav_bytes, grammar=None):
    """WAV (16 kHz, mono, 16-bit) → таньсан үгс [{word, start, end, conf}]."""
    import vosk
    with wave.open(io.BytesIO(wav_bytes)) as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            return []
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    rec = vosk.KaldiRecognizer(model(), rate, grammar) if grammar else vosk.KaldiRecognizer(model(), rate)
    rec.SetWords(True)
    toks = []
    for i in range(0, len(frames), 8000):
        if rec.AcceptWaveform(frames[i:i + 8000]):
            toks += json.loads(rec.Result()).get("result") or []
    return toks + (json.loads(rec.FinalResult()).get("result") or [])


def transcribe(wav_bytes, practice=False):
    """WAV (16 kHz, mono, 16-bit) → (текст, дундаж итгэл). Танихгүй бол ("", 0).
    practice=True: англи дасгал — хэл нь мэдэгдэж байгаа тул итгэлцүүрийн шаардлага зөөлөн."""
    if not enabled() or not wav_bytes or not available():
        return "", 0.0
    try:
        toks = _decode(wav_bytes)
    except Exception as e:
        log.warning("Offline дуу таних: %s", e)
        return "", 0.0
    words = [t for t in toks if t.get("word") and t["word"] != "[unk]"]
    if not words:
        return "", 0.0
    confs = [float(t.get("conf", 0)) for t in words]
    avg = sum(confs) / len(confs)
    text = " ".join(t["word"] for t in words)
    min_avg = float(cfg().get("offline_min_confidence", 0.80))
    # Тод англи тушаал: 2-25 үг, дундаж итгэл өндөр, аль ч үг хэт бүдэг биш.
    # Монгол яриаг англи загвар ихэвчлэн бага итгэлтэй таньдаг тул энэ шүүлтүүрээр Gemini руу шилжинэ.
    if practice:
        return (text, avg) if avg >= 0.6 else ("", avg)
    if not (2 <= len(words) <= 25) or avg < min_avg or min(confs) < 0.45:
        return "", avg
    return text, avg
