"""Яриа: самбар, жижиг цонх, “Hey Ted”, Telegram — бүгд НЭГ ярианы санах ойтой.

“Багш А-г өвчтэй гэж тэмдэглэ” → “Үгүй ээ, чөлөөтэй” · “Маргааш 3 цагт уулзалт товло” → “4 цаг болго” гэхэд TED өмнөхийг ойлгоно.
Санах ой зөвхөн RAM-д, сүүлийн 15 минутынх (дараа нь өөрөө мартана).
"""
import re
import threading
import time
from collections import deque

from .config import CFG

IDLE = 900
_turns, _lock = deque(maxlen=14), threading.Lock()
_pending = {}

YES = re.compile(r"^(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|please do|correct|right|confirm|тийм|тиймээ|тэг|тэгье|тэгээрэй|за|зөв|болно|хий|хийчих)"
                 r"([\s,]+(please|sir|ted|do it|go ahead|yes|тэг|тэгээрэй|хий|ээ))*$", re.I)
# Зөвхөн цэвэр татгалзал. “No, for October” бол засвар тул Gemini-д очно
NO = re.compile(r"^(no|nope|nah|cancel|stop|don't|do not|never mind|forget it|үгүй|болъё|боль|болих|битгий|хэрэггүй)"
                r"([\s,]+(no|thanks|thank you|sir|ted|cancel|do|it|that|don't|ээ|битгий|хий|хийгээрэй|баярлалаа))*$", re.I)


def _clean(s):
    return re.sub(r"[.!?…,]+$", "", " ".join((s or "").replace("’", "'").split()))


def is_yes(text):
    return bool(YES.match(_clean(text)))


def is_no(text):
    return bool(NO.match(_clean(text)))


def add(who, text):
    if text:
        with _lock:
            if _turns and time.time() - _turns[-1][0] > IDLE:
                _turns.clear()
            _turns.append((time.time(), who, " ".join(str(text).split())[:400]))


def history():
    """Gemini-д өгөх өмнөх яриа, хуучнаас шинэ рүү."""
    with _lock:
        if not _turns or time.time() - _turns[-1][0] > IDLE:
            return []
        return [f"{who}: {text}" for _, who, text in _turns]


def clear():
    _pending.clear()
    with _lock:
        _turns.clear()


def ran(name, params, entry):
    """Гүйцэтгэсэн тушаалын үр дүн — “түүнийг маргааш болго” гэхэд юуг хэлж байгааг мэдэхэд."""
    shown = ", ".join(f"{k}={v}" for k, v in (params or {}).items() if v)
    add("TED", f"[{'ГҮЙЦЭТГЭСЭН' if entry.get('ok') else 'БҮТСЭНГҮЙ'}: {name} ({shown}) — {' '.join(entry.get('log') or [])[:200]}]")


# ---- Дуугаар “Тийм” гэж батлах тушаал ----
def ask(plan):
    _pending.clear()
    _pending.update(plan=plan, ts=time.time())


def has_pending():
    return bool(_pending) and time.time() - _pending["ts"] < 90


def take_pending():
    p = dict(_pending)
    _pending.clear()
    return p["plan"] if p and time.time() - p["ts"] < 90 else None


def plan(text, via="text"):
    """Текст → юу хийхийг ойлгох (өмнөх яриатай нь), файл/ажлын хариуг угсрах, англи засвар. Самбар, дуу, Telegram бүгд үүнийг дуудна."""
    from . import agenda, brain, coach, engine, pc, search
    text = re.sub(r"^(?:(?:hey[\s,]+)?ted[\s,.!]+|хэй,? тэд[\s,.!]+|тэд[,.!]\s*)(?=\S)", "", text.strip(), flags=re.I)
    said = [h.split(": ", 1)[1] for h in history() if h.startswith("Эзэн: ")]
    # 1) Компьютер удирдах энгийн тушаал: энд шууд, Gemini-гүй. 2) Тийм маягийн чөлөөт тушаал: жижиг plan_pc. 3) Бусад нь ерөнхий төлөвлөгч
    p = pc.plan_local(text, via)
    if p:
        if p.get("steps") and coach.language(text) == "mn":
            better = pc.describe(p["steps"], en=True) + "."
            if not re.search(r"[а-яөүё]", better, re.I):                 # “Remind me to амраарай” мэт хольсныг заахгүй
                p["better"] = better
    elif pc.enabled() and brain.gemini_key() and pc.looks_like(text):
        p = pc.plan_ai(text, via, said, coach.enabled())
    if not p:
        p = brain.plan_command(text, engine.commands(), engine.STATE.get("metrics") or [],
                               {**engine.command_context(), "history": history(), "coach": coach.enabled(), "voice": via == "voice", "pc": True})
        if p.get("type") == "pc":
            fix = {k: p.get(k, "") for k in ("better", "tip")}
            p = pc.plan_ai(text, via, said) or {"type": "answer", "say": brain.L("Компьютер дээр юу хийхийг ойлгосонгүй. Өөрөөр хэлж үзнэ үү.",
                                                                                 "I'm not sure what to do on the computer. Please say it another way.")}
            p.update(fix)
    fix = coach.record(text, p.pop("better", ""), p.pop("tip", ""), via)
    if p.get("type") == "files":
        q = p.get("query") or text
        r = search.ask(q)
        p = {"type": "files", "query": q, "say": r["answer"], "sources": r["sources"]}
        pc.LAST_FILES[:] = [s["path"] for s in r["sources"]]            # “open the first one”
    elif p.get("type") == "agenda":
        p = agenda.answer(p.get("when") == "week")
    if fix:
        p["coach"] = fix
    add("Эзэн", text)
    extra = ""
    if p.get("type") == "macro":
        shown = ", ".join(f"{k}={v}" for k, v in (p.get("params") or {}).items() if v)
        extra = f" [САНАЛ БОЛГОСОН, хараахан хийгээгүй: {p.get('macro')} ({shown})]"
    elif p.get("type") == "pc":
        extra = f" [КОМПЬЮТЕР: {pc.describe(p['steps'], en=False)}]"
    elif p.get("sources"):
        extra = " [файлууд: " + "; ".join(s["name"] for s in p["sources"][:5]) + "]"
    add("TED", (p.get("say") or "") + extra)
    return p


def followup_seconds():
    """TED хариулсны дараа “Hey Ted” гэж дахин хэлэхгүйгээр үргэлжлүүлж болох хугацаа (0 = унтраалттай)."""
    w = (CFG.get("voice") or {}).get("wake") or {}
    return 0 if w.get("followup", True) is False else 6
