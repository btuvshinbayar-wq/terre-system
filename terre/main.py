"""FastAPI сервер: самбар + API + далд давтамжит шалгалт."""
import asyncio
import contextlib
import datetime
import json
import logging
import os
import re
import secrets
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from . import brain, engine, files, health, journal, learn, organizer, store, tasks, updater, voice
from .config import CFG, DATA, DEMO, EN, HOME, ROOT, address, gemini_key, greeting, lang, save_config_value, set_config_value, source_enabled

log = logging.getLogger("terre")


def _L(mn, en):
    return en if EN() else mn

LOOP = None


# ======================= Нэвтрэх токен =======================
def dashboard_token():
    p = DATA / "dashboard_token"
    if not p.exists():
        p.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


TOKEN = dashboard_token()
LOCKED_PAGE = """<!DOCTYPE html><html lang="mn"><meta charset="utf-8"><title>TED</title>
<body style="background:#050910;color:#d8e6f3;font:16px Segoe UI,sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
<div style="text-align:center"><div style="font-size:12px;letter-spacing:5px;color:#38d6f5">TED</div>
<h2 style="font-weight:400">Самбарыг tray icon-оос эсвэл Эхлэх цэснээс нээнэ үү</h2>
<p style="color:#7d93ab">Аюулгүй байдлын үүднээс самбарыг зөвхөн TED өөрөө нээж болно.</p></div></body></html>"""


async def _wait_for_internet(timeout=60):
    import socket
    for _ in range(timeout // 3):
        try:
            await asyncio.to_thread(socket.create_connection, ("www.google.com", 443), 3)
            return True
        except OSError:
            await asyncio.sleep(3)
    return False


async def _startup_sequence():
    from . import desktop
    import sys
    st = CFG.get("startup", {})
    updated = "--updated" in sys.argv        # шинэчлэлтийн дараа: самбар аль хэдийн нээлттэй, өдрийн мэдээг дахин уншихгүй
    if st.get("open_browser", True) and not updated:
        desktop.open_window("/")
    if updated:
        asyncio.create_task(_after_update())
    try:   # 2026-11-17: дуудах үг худал асаж бичигдсэн яриаг журналаас нэг удаа арилгана (TED-ийн өөрийн бичлэг)
        if learn.kv_get("purged_voice_v1", "") != "1":
            with journal._lock:
                journal._db.execute("DELETE FROM activity WHERE kind='voice'")
                journal._db.commit()
            learn.kv_set("purged_voice_v1", "1")
    except Exception as e:
        log.warning("Дуут бичлэг цэвэрлэх: %s", e)
    if not DEMO:
        try:
            from . import demo
            gone = await asyncio.to_thread(demo.purge)
            if gone:
                log.info("Демо горимын %s бичлэгийг цэвэрлэлээ", gone)
        except Exception as e:
            log.warning("Демо бичлэг цэвэрлэж чадсангүй: %s", e)
    await _wait_for_internet()
    try:
        await engine.run_cycle()
    except Exception:
        log.exception("Эхний шалгалт амжилтгүй")
    if not DEMO:
        await engine.rescan_security()
    if engine.sm_enabled() and CFG.get("school_manager", {}).get("open_at_startup") and not DEMO:
        try:
            await engine.start_school_manager()
        except Exception as e:
            log.warning("School Manager асаасангүй: %s", e)
    await engine.make_briefing(speak=st.get("speak", True) and not updated)


async def _after_update():
    """Шинэ хувилбар амжилттай ассаныг helper баталсны дараа журналд бичиж, дуугаар хэлнэ."""
    for _ in range(60):
        s = updater.status()
        if s.get("state") not in updater.BUSY:
            break
        await asyncio.sleep(1)
    if s.get("state") != "done":
        return
    v = updater.version()
    back = s.get("mode") == "rollback"
    journal.add("system", (f"TED өмнөх хувилбар руу буцлаа: {s.get('from')} → {v}" if back else f"TED шинэчлэгдлээ: {s.get('from')} → {v}"), who="Та")
    await voice.speak(_L(f"Шинэчлэлт дууслаа. Одоо {v} хувилбар ажиллаж байна.", f"Update complete, {address()}. I am now version {v}.")
                      if not back else _L(f"Өмнөх {v} хувилбар руу буцлаа.", f"I am back on version {v}, {address()}."), path=DATA / "say.mp3")


async def _background_loop():
    minutes = max(2, int(CFG.get("refresh_minutes", 10)))
    while True:
        await asyncio.sleep(minutes * 60)
        try:
            urgent = await engine.run_cycle()
            if urgent:
                msg = (f"{address()}, {len(urgent)} new urgent message{'s' if len(urgent) > 1 else ''}. {urgent[0]['summary']}" if EN()
                       else f"{address()}, яаралтай {len(urgent)} шинэ мессеж ирлээ. {urgent[0]['summary']}")
                await voice.speak(msg, path=voice.ALERT_MP3)
        except Exception:
            log.exception("Далд шалгалт амжилтгүй")


async def _watchdog():
    """Сервер 30 сек-ээс удаан гацвал бүх урсгалын байдлыг data/hang.log-д бичнэ (алдааг олоход)."""
    import faulthandler
    try:
        f = open(DATA / "hang.log", "a", encoding="utf-8")
    except OSError:
        return
    f.write(f"\n=== TED асав {datetime.datetime.now().isoformat(timespec='seconds')} ===\n")
    f.flush()
    try:
        while True:
            faulthandler.dump_traceback_later(30, repeat=True, file=f)   # 5 сек тутам цагийг дахин эхлүүлнэ
            await asyncio.sleep(5)
    finally:
        faulthandler.cancel_dump_traceback_later()


@contextlib.asynccontextmanager
async def lifespan(app):
    global LOOP
    LOOP = asyncio.get_running_loop()
    from . import telegram_bot
    if telegram_bot.start(LOOP):
        health.ok("Telegram bot", "Ажиллаж байна")
    from . import wake
    if wake.start(LOOP, _wake_command):
        log.info("Дуудах үг эхэллээ")
    if source_enabled("app_notifications") and not DEMO:
        from .connectors import notifications
        notifications.start()       # Viber/Discord/Messenger-ийн мэдэгдлийг 15 сек тутам санах ойд авна
    tasks_ = [asyncio.create_task(_startup_sequence()), asyncio.create_task(_background_loop()),
              asyncio.create_task(engine.scheduler_loop()), asyncio.create_task(_watchdog()), asyncio.create_task(engine.reminder_loop())]
    from . import winctl
    if winctl.IS_WIN:
        tasks_.append(asyncio.create_task(asyncio.to_thread(winctl.apps)))      # программын жагсаалтыг урьдчилан бэлдэнэ
    yield
    for t in tasks_:
        t.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def auth(request: Request, call_next):
    path = request.url.path
    if request.query_params.get("k") == TOKEN and request.method == "GET" and not path.startswith("/api/"):
        resp = RedirectResponse(str(request.url.remove_query_params("k")), status_code=302)
        resp.set_cookie("terre", TOKEN, httponly=True, samesite="strict", max_age=3600 * 24 * 365)
        return resp
    ok = request.cookies.get("terre") == TOKEN or request.headers.get("x-terre-token") == TOKEN
    if not ok:
        if path.startswith("/api/"):
            return Response('{"detail":"unauthorized"}', status_code=401, media_type="application/json")
        return HTMLResponse(LOCKED_PAGE, status_code=401)
    return await call_next(request)


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


async def _awrap(coro):
    try:
        return await coro
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/quick")
def quick():
    return FileResponse(ROOT / "web" / "quick.html", headers={"Cache-Control": "no-store"})


_ASSETS = {"ted-head.js": "application/javascript", "ted-head.glb": "model/gltf-binary"}

# ---- TED-ийн дүр (эзний өөрийн зураг) — зөвхөн энэ компьютерт (DATA) хадгална, repo-д орохгүй ----
_AV_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _avatar_file():
    for ext in ("jpg", "png", "webp"):
        p = DATA / f"avatar.{ext}"
        if p.exists():
            return p
    return None


_CLIP_KINDS = ("enter", "idle", "exit")          # алхаж ирээд гар өргөх · гэрэлтэй зогсох (давтана) · гар буулгаж эргэж явах
_CLIP_EXT = {"video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov"}


def _clip_file(kind):
    for ext in ("mp4", "webm", "mov"):
        p = DATA / f"avatar-{kind}.{ext}"
        if p.exists():
            return p
    return None


def _avatar_json():
    try:
        return json.loads((DATA / "avatar.json").read_text("utf-8"))
    except Exception:
        return {}


def _avatar_meta():
    f = _avatar_file()
    clips = {k: int(c.stat().st_mtime) for k in _CLIP_KINDS if (c := _clip_file(k))}
    if not f and not clips:
        return {"has": False}
    m = _avatar_json()
    return {"has": True, "v": int(f.stat().st_mtime) if f else 0, "photo": bool(f), "clips": clips,
            "tip": m.get("tip") or [0.751, 0.437], "lumos_at": m.get("lumos_at")}


@app.get("/api/avatar/clip/{kind}")
def avatar_clip_get(kind: str):
    f = _clip_file(kind) if kind in _CLIP_KINDS else None
    if not f:
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-store"})


@app.post("/api/avatar/clip/{kind}")
async def avatar_clip_upload(kind: str, request: Request):
    ext = _CLIP_EXT.get((request.headers.get("content-type") or "").split(";")[0].strip())
    if kind not in _CLIP_KINDS or not ext:
        raise HTTPException(400, "MP4 эсвэл WEBP/WEBM видео сонгоно уу")
    body = await request.body()
    if not body or len(body) > 150 * 1024 * 1024:
        raise HTTPException(400, "Видео хоосон эсвэл хэт том (150 MB хүртэл)")
    for e in ("mp4", "webm", "mov"):
        (DATA / f"avatar-{kind}.{e}").unlink(missing_ok=True)
    (DATA / f"avatar-{kind}.{ext}").write_bytes(body)
    return _avatar_meta()


@app.post("/api/avatar/clip/{kind}/remove")
def avatar_clip_remove(kind: str):
    for e in ("mp4", "webm", "mov"):
        (DATA / f"avatar-{kind}.{e}").unlink(missing_ok=True)
    return _avatar_meta()


@app.post("/api/avatar/lumos")
def avatar_lumos(b: dict):
    """«Алхаж ирэх» видеоны хэдэн дэх секундэд саваа гэрэлтэхийг тэмдэглэнэ."""
    m = _avatar_json()
    try:
        at = float(b["at"])
    except Exception:
        raise HTTPException(400, "at: секунд")
    if at < 0:
        m.pop("lumos_at", None)          # хоосон = видео дуусахаас өмнөхөн
    else:
        m["lumos_at"] = at
    (DATA / "avatar.json").write_text(json.dumps(m), "utf-8")
    return _avatar_meta()


@app.get("/api/avatar")
def avatar_get():
    f = _avatar_file()
    if not f:
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-store"})


@app.post("/api/avatar")
async def avatar_upload(request: Request):
    ext = _AV_EXT.get((request.headers.get("content-type") or "").split(";")[0].strip())
    if not ext:
        raise HTTPException(400, "JPG, PNG эсвэл WEBP зураг сонгоно уу")
    body = await request.body()
    if not body or len(body) > 20 * 1024 * 1024:
        raise HTTPException(400, "Зураг хоосон эсвэл хэт том (20 MB хүртэл)")
    for e in ("jpg", "png", "webp"):
        (DATA / f"avatar.{e}").unlink(missing_ok=True)
    (DATA / f"avatar.{ext}").write_bytes(body)
    m = _avatar_json(); m.pop("tip", None)               # шинэ зурагт савааны үзүүрийг дахин заана
    (DATA / "avatar.json").write_text(json.dumps(m), "utf-8")
    return _avatar_meta()


@app.post("/api/avatar/tip")
def avatar_tip(b: dict):
    try:
        x, y = float(b["tip"][0]), float(b["tip"][1])
    except Exception:
        raise HTTPException(400, "tip: [x, y]")
    m = _avatar_json(); m["tip"] = [min(1, max(0, x)), min(1, max(0, y))]
    (DATA / "avatar.json").write_text(json.dumps(m), "utf-8")
    return _avatar_meta()


@app.post("/api/avatar/remove")
def avatar_remove():
    for e in ("jpg", "png", "webp"):
        (DATA / f"avatar.{e}").unlink(missing_ok=True)
    for k in _CLIP_KINDS:
        for e in ("mp4", "webm", "mov"):
            (DATA / f"avatar-{k}.{e}").unlink(missing_ok=True)
    (DATA / "avatar.json").unlink(missing_ok=True)
    return {"has": False}


@app.get("/assets/{name}")
def asset(name: str):
    """Самбарын тогтмол файл (TED-ийн 3D толгой гэх мэт) — зөвхөн жагсаалтад байгаа нэр."""
    if name not in _ASSETS:
        raise HTTPException(404)
    return FileResponse(ROOT / "web" / "assets" / name, media_type=_ASSETS[name], headers={"Cache-Control": "max-age=86400"})


# ======================= Төлөв =======================
@app.get("/api/state")
def state():
    return {
        "owner": address(),
        "greeting": greeting(),
        "lang": lang(),
        "demo": DEMO,
        "auto_actions": bool(CFG.get("auto_actions")),
        "sources": _sources(),
        **engine.STATE,
        "counts": store.today_counts(),
        "urgent": store.by_status(["urgent"], 30),
        "pending": store.by_status(["pending"], 50),
        "auto": store.by_status(["auto", "auto_done"], 40),
        "done": store.by_status(["sent", "dismissed", "handled"], 15),
        "sm": DEMO or engine.sm_enabled(),
        "macros": _commands_for_ui(),
        "sm_running": engine.STATE.get("sm_running"),
        "sm_lists": _sm_lists(),
        "files": {"moved": files.recent(["moved"], 15), "suggested": files.recent(["suggested"], 30),
                  "stats": files.stats(), "categories": files.categories(), "root": files.root(),
                  "unconnected_moved": files.unconnected_count()},
        "folders": organizer.folders_overview(),
        "tasks": {"open": tasks.open_tasks(), "done": tasks.done_recent(8)},
        "health": health.report(),
        "has_gemini": bool(gemini_key()),
        "app_notif": source_enabled("app_notifications"),
        "switches": _switches(),
        "coach": _coach_badge(),
        "pc": _pc_state(),
        "avatar": _avatar_meta(),
        "voice_ok": bool(gemini_key()) or _offline_voice(),
        "update": {"version": updater.version(), "available": updater.LAST.get("available")},
    }


def _pc_state():
    from . import pc
    return pc.summary()


def _coach_badge():
    from . import coach
    return coach.badge()


def _offline_voice():
    from . import stt
    return stt.enabled() and stt.available()


def _sources():
    names = {"gmail": "Gmail", "google_calendar": "Google Calendar", "google_chat": "Google Chat",
             "outlook": "Outlook", "telegram": "Telegram"}
    out = list(names.values()) if DEMO else [v for k, v in names.items() if source_enabled(k)]
    if not DEMO:
        from .connectors import imap_mail
        out += [a["name"] for a in imap_mail.accounts()]
    if DEMO or engine.sm_enabled():
        out.append("School Manager")
    if files.cfg().get("enabled", True):
        out.append(_L("Файл эмхлэгч", "File organizer"))
    if gemini_key():
        out.append("Gemini AI")
    return out


def _sm_lists():
    """Тушаалын талбарт санал болгох жагсаалт (School Manager-ийн жинхэнэ өгөгдөл + TED-ийн эмхэлсэн файлууд)."""
    st = engine.STATE.get("sm_state") or {}
    out = {k: st.get(k, []) for k in ("teachers", "plans", "evaluations", "observations", "curriculum_teachers")}
    recent = [f.get("dest") or f.get("src") for f in files.recent(["moved"], 200)]
    recent = [p for p in recent if p]
    out["docs"] = [p for p in recent if p.lower().endswith((".docx", ".doc", ".pdf", ".xlsx", ".xls"))][:60]
    out["jsons"] = [p for p in recent if p.lower().endswith(".json")][:40]
    return out


def _commands_for_ui():
    sched = {j["command"]: j["at"] for j in (CFG.get("school_manager", {}).get("schedule") or [])}
    from . import i18n
    return [{**i18n.command_for_ui(c), "schedule": sched.get(c["name"])} for c in engine.commands()]


@app.get("/api/speaking")
def speaking():
    from . import wake
    vp = engine.STATE.get("voice_plan")
    return {"on": voice.SPEAKING["on"], "wake": wake.STATE["status"], "voice_plan_ts": vp["ts"] if vp else 0,
            "rang": engine.STATE.get("rang")}


@app.post("/api/wake/pause")
def wake_pause(b: dict):
    from . import wake
    wake.set_paused(bool(b.get("on")))
    return {"ok": True, "status": wake.STATE["status"]}


@app.get("/api/voice-plan")
def voice_plan():
    return engine.STATE.get("voice_plan") or {}


# ======================= Мессеж =======================
class SendBody(BaseModel):
    body: str


class RedraftBody(BaseModel):
    instruction: str


@app.post("/api/items/{item_id:path}/send")
async def send(item_id: str, b: SendBody):
    try:
        r = await engine.send(item_id, b.body)
    except Exception as e:
        raise HTTPException(500, f"Илгээж чадсангүй: {e}")
    return {"ok": True, **(r or {})}


@app.post("/api/items/{item_id:path}/apply")
async def apply(item_id: str):
    await _awrap(engine.apply(item_id))
    return {"ok": True}


@app.post("/api/items/{item_id:path}/dismiss")
def dismiss(item_id: str):
    _wrap(engine.dismiss, item_id)
    return {"ok": True}


@app.post("/api/items/{item_id:path}/read")
async def mark_read(item_id: str):
    await _awrap(engine.mark_read(item_id))
    return {"ok": True}


@app.post("/api/items/{item_id:path}/trash")
async def trash(item_id: str):
    await _awrap(engine.trash(item_id))
    return {"ok": True}


@app.post("/api/items/{item_id:path}/block")
async def block(item_id: str):
    key = await _awrap(engine.block(item_id))
    return {"ok": True, "blocked": key}


@app.get("/api/blocked")
def blocked_list():
    return {"blocked": engine.blocked()}


@app.post("/api/blocked/remove")
def blocked_remove(b: dict):
    key = str(b.get("sender", "")).strip().lower()
    engine._save_blocked([x for x in engine.blocked() if x != key])
    journal.add("mail", f"Блокоос гаргав: {key}"[:200], who="Та")
    return {"ok": True}


@app.post("/api/sm/plan/{plan_id}/status")
async def sm_plan_status(plan_id: str, b: dict):
    r = await _awrap(engine.sm_plan_status(plan_id, b.get("status") or "биелсэн"))
    return {"ok": True, "result": r}


@app.post("/api/items/{item_id:path}/redraft")
async def redraft(item_id: str, b: RedraftBody):
    item = store.get(item_id)
    if not item:
        raise HTTPException(404)
    text = await _awrap(asyncio.to_thread(brain.redraft, item, b.instruction))
    store.update(item_id, draft=text)
    return {"draft": text}


@app.post("/api/items/{item_id:path}/promote")
async def promote(item_id: str):
    item = store.get(item_id)
    if not item:
        raise HTTPException(404)
    draft = item.get("draft") or await _awrap(asyncio.to_thread(brain.redraft, item, "Энэ мессежид товч, эелдэг хариу бич"))
    engine.promote(item_id, draft)
    return {"ok": True}


@app.post("/api/refresh")
async def refresh():
    await engine.run_cycle()
    await engine.make_briefing(speak=False)
    return {"ok": True}


# ======================= Тушаал, дуу =======================
class CommandBody(BaseModel):
    text: str


class MacroBody(BaseModel):
    name: str
    params: dict = {}


async def _plan(text, via="text"):
    from . import talk
    return await asyncio.to_thread(talk.plan, text, via)


async def _run_pc(steps):
    """Компьютер удирдах алхмуудыг гүйцэтгэж, үр дүнг ярианд бичнэ."""
    from . import pc, talk
    r = await asyncio.to_thread(pc.run, steps)
    talk.add("TED", f"[{'ХИЙСЭН' if r['ok'] else 'БҮТСЭНГҮЙ'}: {pc.describe(steps, en=False)}] {r['say']}")
    return r


async def _plan_and_do(text, via="text"):
    """Самбар, жижиг цонх: компьютерийн тушаалыг тэр дор нь хийнэ. “Yes” хэрэгтэй бол зөвхөн id буцаана (алхмыг браузерт өгөхгүй)."""
    from . import pc, talk
    if pc._waiting and (talk.is_yes(text) or talk.is_no(text)):       # “Shut down?” гэсний дараа “yes” гэж бичсэн
        return {"type": "answer", **await pc_answer(next(reversed(pc._waiting)), "yes" if talk.is_yes(text) else "no")}
    p = await _plan(text, via)
    if p.get("type") != "pc":
        return p
    if p["confirm"]:
        return {"type": "pc", "id": pc.hold(p["steps"]), "say": p["say"], "confirm": True, "coach": p.get("coach")}
    r = await _run_pc(p["steps"])
    if r["mode"] in ("dictate", "control"):            # самбарын микрофоноор бус, “Hey Ted”-ээр ажилладаг горим
        r["say"] = _L("Үүнийг “Хэй Тэд” гэж дуудаад хэлээрэй.", "Please say “Hey Ted” first, then “keep listening” or “start dictation”.")
    return {"type": "answer", "say": r["say"] or pc.describe(p["steps"]) + " ✓", "ok": r["ok"], "quiet": r["quiet"], "coach": p.get("coach")}


@app.post("/api/command")
async def command(b: CommandBody):
    return await _awrap(_plan_and_do(b.text))


@app.get("/api/pc")
def pc_get():
    from . import pc
    return pc.summary()


@app.post("/api/pc/{pid}/{answer}")
async def pc_answer(pid: str, answer: str):
    from . import pc
    steps = pc.take(pid)
    if answer != "yes":
        return {"ok": True, "say": _L("За, болилоо.", "Okay, I won't do it.")}
    if not steps:
        raise HTTPException(410, _L("Хугацаа нь өнгөрсөн. Дахин хэлнэ үү.", "This has expired. Please tell me again."))
    r = await _run_pc(steps)
    return {**r, "say": r["say"] or pc.describe(steps) + " ✓"}


@app.post("/api/reminders/{rid}/cancel")
def reminder_cancel(rid: int):
    from . import reminders
    reminders.set_status(rid, "off")
    return {"ok": True}


@app.post("/api/voice")
async def voice_command(request: Request):
    """Самбар/quick цонхны микрофоноос ирсэн WAV → текст → тушаал."""
    audio = await request.body()
    from . import stt
    if not gemini_key() and not (stt.enabled() and stt.available()):
        raise HTTPException(400, _L("Дуугаар командлахад Gemini API түлхүүр хэрэгтэй (config.yaml → gemini.api_key)",
                                    "Voice commands need a Gemini API key or offline English (pip install vosk)"))
    text = await _transcribe(audio, request.headers.get("content-type", "audio/wav"))
    if not text:
        return {"text": "", "plan": {"type": "answer", "say": _L("Сонсогдсонгүй. Дахин оролдоно уу.", "Sorry, I didn't catch that. Please try again.")}}
    journal.add("voice", f"Дуут тушаал: «{text}»", who="Та")
    return {"text": text, "plan": await _awrap(_plan_and_do(text, "voice"))}


async def _transcribe(audio, mime="audio/wav", short=False):
    """Мэддэг, эсвэл таны хоолойгоор сурсан тушаалыг компьютер дээрээ шууд; бусад бүх яриаг (монгол, англи) Gemini-ээр текст болгоно.
    Чөлөөт англи танилтыг зөвхөн түлхүүр, интернэтгүй үед хэрэглэнэ: монгол яриаг тэр утгагүй англи болгодог.
    short: TED-ийн асуултын хариу байж болох тул “yes”, “no” гэсэн ганц үгийг ч компьютер дээрээ таньна."""
    from . import stt, talk
    if short and "wav" in (mime or "") and stt.enabled():
        text, conf = await asyncio.to_thread(stt.transcribe, audio, True)
        if conf >= .8 and (talk.is_yes(text) or talk.is_no(text)):
            return text
    if "wav" in (mime or "") and stt.enabled():
        text = (await asyncio.to_thread(stt.command, audio))[0]
        if text:
            return text
    if gemini_key():
        text = await asyncio.to_thread(brain.transcribe, audio, mime, "followup" if short else "")
        if text is not None:
            return text
    if "wav" in (mime or "") and stt.enabled():
        text, conf = await asyncio.to_thread(stt.transcribe, audio)
        if text:
            log.info("Offline англи таних (%.2f): %s", conf, text)
        return text
    return ""


def _followup():
    from . import talk
    return talk.followup_seconds()


async def _say(text):
    await voice.speak(text[:450], path=DATA / "say.mp3")


def _show_voice(text, plan):
    """Дуут ярианы асуулт, хариултыг самбарын ярианы хэсэгт гаргана."""
    engine.STATE["voice_plan"] = {"text": text, "plan": plan, "ts": time.time()}


async def _run_by_voice(cmd, params):
    entry = await engine.run_command(cmd["name"], params, who="Дуут тушаал")
    lines = [x.lstrip("✓→ ").strip() for x in entry.get("log", []) if x]
    lines = [x for x in lines if ":\\" not in x and "http" not in x and not x.startswith("School Manager дээр")]
    if entry.get("ok"):
        return entry.get("say") or _L("Хийлээ. " + ". ".join(lines[:2]), "Done.")
    return _L("Чадсангүй. " + " ".join(lines[:1]), "Sorry, that did not work. Please check the dashboard.")


_unanswered = {"on": False}


WRONG = re.compile(r"(?:энэ |тэр )?(?:буруу|биш)(?: ?(?:байна|шүү|ээ|шүү дээ))*|(?:that(?:'s| is|’s) )?(?:wrong|not right|not what i (?:said|meant))|үгүй,? буруу", re.I)


async def _do_pc(text, plan, wav=None):
    """Дуугаар: компьютерийн тушаалыг хийнэ. Бүтсэн энгийн үйлдэлд ярихгүй, зөвхөн богино дохио. → wake.py-д өгөх горим."""
    from . import pc, wake
    r = await _run_pc(plan["steps"])
    if wav and r["ok"]:                     # ойлгож, хийж чадсан энгийн тушаалыг таны хоолойгоор санана (дараа нь интернэтгүй, шууд)
        from . import stt
        asyncio.get_running_loop().run_in_executor(None, stt.learn, wav, text)
    if r["mode"] == "dictate":
        try:
            title = await asyncio.to_thread(pc.writable_title)
            r["say"] = _L("Бичиж байна. Дуусахдаа “stop dictation” гэж хэлээрэй.", "Go ahead, I'm writing. Say “stop dictation” when you finish.")
            log.info("Хэлснийг бичих: %s", title)
        except pc.PcError as e:
            r.update(say=str(e), mode="")
    elif r["mode"] == "control":
        r["say"] = _L("Сонсож байна. Дуусахдаа “stop listening” гэж хэлээрэй.", "I'm listening. Just give me commands. Say “stop listening” when you finish.")
    elif r["mode"] == "stop":
        r["say"] = _L("За.", "Okay.")
    _show_voice(text, {"type": "answer", "say": r["say"] or pc.describe(plan["steps"]) + " ✓", **({"coach": plan["coach"]} if plan.get("coach") else {})})
    if r["say"]:
        await _say(r["say"])
    else:
        await asyncio.to_thread(wake._beep, 1760, 70)
    return r["mode"] or True


DICTATE_STOP = re.compile(r"(?:please )?(?:stop|end|finish)(?: the)? (?:dictation|dictating|writing)|that(?:'s| is) all|(?:бичихээ |одоо )?(?:боль|зогс|болно|дууслаа|боллоо)\w*", re.I)
DICTATE_LINE = re.compile(r"new (line|paragraph)|шинэ (мөр|догол мөр)", re.I)


async def _dictate_chunk(wav):
    """Хэлснийг бичих горимын нэг хэсэг → идэвхтэй цонхонд. True = үргэлжлүүлнэ."""
    from . import pc, stt
    text = (await asyncio.to_thread(stt.command, wav))[0]
    if text in ("start dictation", "stop dictating", "stop dictation"):      # энэ горимд “start”, “stop” хоёр ойролцоо сонсогддог
        text = "stop dictation"
    if text not in ("stop dictation", "stop listening", "new line"):
        text = (await asyncio.to_thread(brain.transcribe, wav, "audio/wav", "dictate") if gemini_key()
                else (await asyncio.to_thread(stt.transcribe, wav, True))[0])
    bare = re.sub(r"[\s.!?…,]+$", "", text or "").replace("’", "'")
    if not bare:
        return True
    if bare == "stop listening" or DICTATE_STOP.fullmatch(bare):
        await _say(_L("За, болилоо.", "Okay, done."))
        return False
    m = DICTATE_LINE.fullmatch(bare)
    try:
        await asyncio.to_thread(pc.type_into_active, ("\n\n" if (m[1] or "").lower() == "paragraph" or m[2] == "догол мөр" else "\n") if m else text.strip() + " ")
    except pc.PcError as e:
        await _say(str(e))
        return False
    return True


async def _wake_command(wav, followup=False, heard=""):
    """«Хэй Тэд» гэж дуудсаны дараах тушаал: текст болгох → ойлгох → (бүрэн бол) биелүүлэх → дуугаар хариулах.
    True буцаавал wake.py хэдэн секунд үргэлжлүүлэн сонсоно ("Hey Ted" гэж дахин хэлэхгүй). wav=None: үргэлжлэл ирсэнгүй.
    "control" | "dictate" | "stop" бол горим солино. heard: компьютер дээр аль хэдийн таньсан тушаал (дахин танихгүй)."""
    from . import i18n, pc, stt, talk, wake
    if wav is None:
        if _unanswered["on"]:              # TED асуулт асуугаад хариу аваагүй — маягтыг самбар дээр нээж өгнө
            _unanswered["on"] = False
            talk.take_pending()
            await asyncio.to_thread(_open_dashboard)
        return False
    if followup == "dictate":
        return await _dictate_chunk(wav)
    text = heard or await _transcribe(wav, "audio/wav", short=followup)
    if not text:
        return False       # тушаал биш (өөр хүнтэй ярьж буй яриа г.м.) — юу ч бичихгүй, хэлэхгүй
    wake.STATE["heard"] = ""
    _unanswered["on"] = False
    if (WRONG.fullmatch(text.strip(" .!,")) or talk.is_no(text)) and not talk.has_pending() and stt.forget_last():
        say = _L("Уучлаарай. Тэгж ойлгохоо болилоо.", "Sorry. I won't understand it that way again.")       # хоолойноос буруу сурсан дээж
        _show_voice(text, {"type": "answer", "say": say})
        await _say(say)
        return True
    pending = talk.take_pending()
    commands = {c["name"]: c for c in engine.commands()}
    if pending and talk.is_no(text):
        say = _L("За, болилоо.", "Okay, I won't do it.")
        _show_voice(text, {"type": "answer", "say": say})
        await _say(say)
        return True
    if pending and pending.get("pc"):
        pc._waiting.clear()                # самбар дээрх “Yes” товчоор хоёр дахь удаагаа хийгдэхгүй
    if pending and talk.is_yes(text) and pending.get("pc"):
        return await _do_pc(text, {"steps": pending["pc"]})
    if pending and talk.is_yes(text) and pending.get("macro") in commands:
        say = await _run_by_voice(commands[pending["macro"]], pending["params"])
        _show_voice(text, {"type": "answer", "say": say})
        await _say(say)
        return True
    try:
        plan = await _plan(text, "voice")
    except Exception as e:
        log.warning("Дуут тушаал: %s", e)
        await _say(_L("Ойлгож чадсангүй.", "Sorry, I didn't understand."))
        return False
    say = plan.get("say") or ""
    auto = (CFG.get("voice") or {}).get("wake", {}).get("auto_run", True)
    if plan.get("type") == "pc":
        if not plan["confirm"] and auto:
            return await _do_pc(text, plan, None if heard else wav)
        _show_voice(text, {"type": "pc", "id": pc.hold(plan["steps"]), "say": say, "confirm": True})
        talk.ask({"pc": plan["steps"]})
        await _say(say if say.endswith("?") else _L(f"{say} Хийх үү?", f"{say} Shall I do it?"))
        return True
    if plan.get("type") != "macro":
        _show_voice(text, plan)
        await _say(say)
        return True
    cmd = commands.get(plan.get("macro"))
    params = {k: v for k, v in (plan.get("params") or {}).items() if str(v).strip()}
    missing = [p["label"] for p in (cmd or {}).get("params", []) if not p.get("optional") and p["name"] not in params]
    name = i18n.t(i18n.NAMES, plan.get("macro") or "")
    ready = cmd and not missing and auto and not cmd.get("confirm")
    if ready and not cmd.get("ask"):
        say = await _run_by_voice(cmd, params)
        _show_voice(text, {"type": "answer", "say": say, **({"coach": plan["coach"]} if plan.get("coach") else {})})
        await _say(say)
        return True
    _show_voice(text, {**plan, "params": params})
    talking = _followup() > 0
    if ready and talking:                   # буцааж болох ч чухал тушаал: "Yes" гэж байж хийнэ
        talk.ask({"macro": cmd["name"], "params": params})
        _unanswered["on"] = True
        detail = ", ".join(str(v) for v in params.values())
        say = _L(f"{name}{f' ({detail})' if detail else ''}. Хийх үү?", f"{name}{f', {detail}' if detail else ''}. Shall I do it?")
    elif missing:
        ask_for = _L(", ", " and ").join(re.sub(r"\s*\(.*?\)", "", i18n.t(i18n.LABELS, m)) for m in missing[:2])
        if talking:
            _unanswered["on"] = True
            say = say if say.rstrip().endswith("?") else _L(f"{ask_for} юу вэ?", f"{name}. Please tell me the {ask_for.lower()}.")
        else:
            say = _L(f"{name} — {ask_for} хэлээгүй байна. Самбар дээр бөглөөд ажиллуулна уу.",
                     "Some details are missing. Please fill them in on the dashboard and run it.")
    elif cmd and cmd.get("confirm"):
        say = _L(f"{name} бэлэн. Бусдад мэдэгдэл очих тул самбар дээр шалгаад ажиллуулна уу.",
                 "It's ready. Other people will be notified, so please check it on the dashboard and run it.")
    else:
        say = _L(f"{name} бэлэн. Самбар дээр ажиллуулна уу.", "It's ready. Please run it on the dashboard.")
    if not _unanswered["on"]:
        await asyncio.to_thread(_open_dashboard)
    await _say(say)
    return True


def _open_dashboard():
    try:
        from . import desktop
        desktop.open_window("/")
    except Exception as e:
        log.info("Самбар нээгдсэнгүй: %s", e)


@app.get("/api/tts")
async def tts(text: str):
    path = DATA / "say.mp3"
    try:
        await voice.synth(text[:600], path)
    except Exception as e:
        raise HTTPException(400, f"Дуу үүсгэж чадсангүй: {e}")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/macros/run")
async def run_macro(b: MacroBody):
    return await engine.run_command(b.name, b.params)


@app.post("/api/talk/clear")
def talk_clear():
    from . import talk
    talk.clear()
    return {"ok": True}


# ======================= English coach =======================
@app.get("/api/coach")
def coach_get():
    from . import coach
    return coach.summary()


@app.post("/api/coach/{cid}/check")
def coach_check(cid: int, b: CommandBody):
    from . import coach
    return _wrap(coach.check, cid, b.text)


@app.post("/api/coach/{cid}/accept")
def coach_accept(cid: int):
    from . import coach
    return _wrap(coach.accept, cid)


@app.post("/api/coach/{cid}/forget")
def coach_forget(cid: int):
    from . import coach
    coach.forget(cid)
    return {"ok": True}


# ======================= Хоолой заах =======================
def _teach_state():
    from . import pc, pc_mn, stt
    known = {x["meaning"]: x["n"] for x in stt.learned()}
    rows = [{"text": t[0].upper() + t[1:], "en": pc.describe(pc.parse(t), en=True), "n": known.pop(pc.describe(pc.parse(t), en=True), 0)} for t in pc_mn.TEACH]
    return {"ok": stt.enabled() and stt.available(), "commands": rows, "other": [{"en": m, "n": n} for m, n in known.items()]}


@app.get("/api/voice/teach")
def teach_get():
    return _teach_state()


@app.post("/api/voice/teach/{i}")
async def teach(i: int, request: Request):
    """Жагсаалтын i дэх тушаалыг хэлсэн бичлэг → яаж сонсогдохыг нь сурна. Бичлэгийг хадгалахгүй, илгээхгүй."""
    from . import pc_mn, stt
    if not 0 <= i < len(pc_mn.TEACH):
        raise HTTPException(404)
    r = await asyncio.to_thread(stt.learn, await request.body(), pc_mn.TEACH[i])
    if not r:
        raise HTTPException(400, "I couldn't hear that clearly. Please say it again.")
    if r == "similar":
        raise HTTPException(409, "That sounds the same as another command to me. Please say it a little slower.")
    return {"result": r}


@app.post("/api/voice/forget")
def teach_forget(b: dict):
    from . import stt
    stt.forget(meaning=str(b.get("en") or "")) if b.get("en") else None
    return _teach_state()


@app.post("/api/coach/listen")
async def coach_listen(request: Request):
    """Дасгалын хариуг микрофоноор хэлэх: WAV → англи текст (эхлээд компьютер дээрээ)."""
    from . import stt
    audio = await request.body()
    text = (await asyncio.to_thread(stt.transcribe, audio, True))[0]
    if not text and gemini_key():
        text = await asyncio.to_thread(brain.transcribe, audio, "audio/wav", "practice")
    if not text:
        raise HTTPException(400, "I didn't catch that. Please try again, or type it.")
    return {"text": text}


@app.post("/api/sm/start")
async def sm_start():
    return await _awrap(engine.start_school_manager())


# ======================= Файл =======================
class FileBody(BaseModel):
    category: str | None = None
    newname: str | None = None


@app.post("/api/files/undo-unconnected")
async def files_undo_unconnected():
    done, failed = await asyncio.to_thread(files.undo_unconnected)
    return {"ok": True, "done": done, "failed": failed}


@app.post("/api/files/{fid}/{action}")
async def file_action(fid: int, action: str, b: FileBody | None = None):
    try:
        if DEMO:
            new = {"approve": "moved", "ignore": "ignored", "undo": "undone"}[action]
            files._set(fid, status=new, **({"category": b.category} if b and b.category else {}),
                       **({"newname": b.newname} if b and b.newname else {}))
        elif action == "approve":
            await asyncio.to_thread(files.approve, fid, b.category if b else None, b.newname if b else None)
        elif action == "ignore":
            files.ignore(fid)
        elif action == "undo":
            await asyncio.to_thread(files.undo, fid)
        else:
            raise HTTPException(404)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, str(e))
    return {"ok": True}


@app.post("/api/open")
def open_path(b: dict):
    """Файлыг Windows дээр нээх / Explorer-т харуулах (зөвхөн индекслэсэн эсвэл TED-ийн мэдэх файл)."""
    from . import search
    p = b.get("path", "")
    if not (search.is_indexed(p) or p.startswith(files.root())):
        raise HTTPException(403, "Энэ файлыг нээх эрхгүй")
    if os.name != "nt":
        raise HTTPException(400, "Зөвхөн Windows дээр")
    import subprocess
    if b.get("reveal"):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    else:
        os.startfile(p)
    return {"ok": True}


# ======================= Хавтас =======================
class FolderBody(BaseModel):
    path: str | None = None
    newname: str | None = None
    mode: str | None = None
    target: str | None = None
    remove_empty: bool = False
    category: str | None = None


@app.post("/api/folders/pick")
async def folder_pick():
    from . import desktop
    try:
        paths = await asyncio.to_thread(desktop.pick_folders)
        return {"paths": paths, "path": paths[0] if paths else ""}
    except Exception as e:
        log.warning("Хавтас сонгох цонх: %s", e)
        raise HTTPException(400, _L(f"Хавтас сонгох цонх нээгдсэнгүй ({e}). Замыг гараар бичнэ үү.",
                                    f"The folder window did not open ({e}). Please type the path instead."))


@app.post("/api/folders")
def folder_add(b: FolderBody):
    return _wrap(organizer.add_folder, b.path or "", b.mode or "off", b.target or "inside")


@app.post("/api/folders/{fid}/update")
def folder_update(fid: int, b: FolderBody):
    _wrap(organizer.update_folder, fid, mode=b.mode, target=b.target)
    return {"ok": True}


@app.post("/api/folders/{fid}/remove")
def folder_remove(fid: int):
    organizer.remove_folder(fid)
    return {"ok": True}


@app.post("/api/folders/{fid}/plan")
def folder_plan(fid: int, b: FolderBody):
    return {"job": _wrap(organizer.create_plan, fid, b.remove_empty)}


@app.get("/api/jobs/{jid}")
def job_get(jid: int):
    j = organizer.job(jid)
    if not j:
        raise HTTPException(404)
    return {**j, "items": organizer.plan_items(jid) if j["status"] in ("ready", "applied", "undone") else []}


@app.post("/api/jobs/{jid}/{action}")
def job_action(jid: int, action: str):
    fn = {"apply": organizer.apply, "undo": organizer.undo, "cancel": organizer.cancel}.get(action)
    if not fn:
        raise HTTPException(404)
    _wrap(fn, jid)
    return {"ok": True}


@app.post("/api/plan/{item_id}/{action}")
def plan_item(item_id: int, action: str, b: FolderBody | None = None):
    if action == "category":
        _wrap(organizer.set_item_category, item_id, b.category if b else None)
    elif action == "rename":
        _wrap(organizer.rename_item, item_id, b.newname if b else "")
    elif action == "skip":
        organizer.skip_item(item_id)
    else:
        raise HTTPException(404)
    return {"ok": True}


# ======================= Хайлт =======================
@app.get("/api/search")
def search_files(q: str):
    from . import search
    return {"results": search.search(q, 25), "stats": search.stats()}


@app.post("/api/ask")
async def ask_files(b: CommandBody):
    from . import search
    return await _awrap(asyncio.to_thread(search.ask, b.text))


@app.post("/api/search/reindex")
async def reindex():
    from . import search
    n = await asyncio.to_thread(search.index_once, 2000)
    return {"indexed": n, **search.stats()}


# ======================= Даалгавар =======================
class TaskBody(BaseModel):
    title: str | None = None
    due: str | None = None
    date: str | None = None
    time: str | None = None
    location: str | None = None


@app.post("/api/tasks")
def task_add(b: TaskBody):
    tid = tasks.add(b.title or "Шинэ даалгавар", b.due or "")
    journal.add("task", f"Даалгавар нэмэв: {b.title}", undo={"type": "task", "id": tid, "delete": True}, who="Та")
    return {"id": tid}


@app.post("/api/tasks/{tid}/{action}")
async def task_action(tid: int, action: str, b: TaskBody | None = None):
    t = tasks.get(tid)
    if not t:
        raise HTTPException(404)
    if action == "done":
        tasks.set_status(tid, "done")
        journal.add("task", f"Хийсэн: {t['title']}", undo={"type": "task", "id": tid, "prev": "open"}, who="Та")
    elif action == "dismiss":
        tasks.set_status(tid, "dismissed")
        journal.add("task", f"Хаав: {t['title']}", undo={"type": "task", "id": tid, "prev": "open"}, who="Та")
    elif action == "update" and b:
        tasks.update(tid, title=b.title, due=b.due)
    elif action == "calendar":
        from . import calendar_write
        m = dict(t.get("track") or {})
        if b:
            m.update({k: v for k, v in {"date": b.date, "time": b.time, "title": b.title, "location": b.location}.items() if v})
        m.setdefault("date", t.get("due"))
        m.setdefault("title", t["title"].lstrip("📅 "))
        ev = await _awrap(asyncio.to_thread(calendar_write.create_event, m))
        tasks.set_status(tid, "done")
        journal.add("calendar", f"Календарьт нэмэв: {m['title']} ({m['date']} {m.get('time', '')})", undo=ev, who="Та")
        engine.STATE["calendar"] = await engine.fetch_calendar([])
    else:
        raise HTTPException(404)
    return {"ok": True}


# ======================= Өдрийн тайлан =======================
class ReportBody(BaseModel):
    ids: list[int] = []
    edits: dict = {}


@app.get("/api/dayreport")
def dayreport_get():
    from . import dayreport
    return dayreport.get() or {}


@app.post("/api/dayreport/build")
async def dayreport_build():
    return await _awrap(engine.day_report(force=True))


@app.post("/api/dayreport/add")
async def dayreport_add(b: ReportBody):
    from . import dayreport
    added = await _awrap(asyncio.to_thread(dayreport.add_items, b.ids, b.edits))
    return {"added": added}


@app.post("/api/dayreport/{iid}/skip")
def dayreport_skip(iid: int):
    from . import dayreport
    dayreport.skip_item(iid)
    return {"ok": True}


# ======================= Журнал, эрүүл мэнд, сурах, тохиргоо =======================
@app.get("/api/journal")
def journal_list(limit: int = 100):
    return {"items": journal.recent(limit)}


@app.post("/api/journal/{aid}/undo")
async def journal_undo(aid: int):
    return await _awrap(journal.undo(aid))


@app.get("/api/health")
def health_get():
    from . import desktop, telegram_bot
    return {**health.report(), "desktop": desktop.STATUS, "telegram_bot": telegram_bot.STATUS, "home": str(HOME)}


@app.get("/api/learn")
def learn_get():
    return learn.summary()


class StyleBody(BaseModel):
    text: str = ""
    kind: str | None = None


@app.post("/api/learn/style")
def learn_style(b: StyleBody):
    learn.kv_set("style_profile", b.text.strip())
    return {"ok": True}


@app.post("/api/learn/rebuild")
async def learn_rebuild():
    return {"style_profile": await _awrap(asyncio.to_thread(learn.update_style_profile))}


@app.post("/api/learn/reset")
def learn_reset(b: StyleBody):
    learn.reset(b.kind)
    return {"ok": True}


@app.post("/api/settings/demo")
def settings_demo(b: dict):
    save_config_value(["demo_mode"], bool(b.get("on")))
    return {"ok": True, "restart": True}


# ---- Самбарын унтраалга: config.yaml-ыг гараар засах шаардлагагүй ----
SWITCHES = {"auto_read": ["auto_actions"], "chats": ["sources", "app_notifications", "enabled"],
            "followup": ["voice", "wake", "followup"], "coach": ["coach", "enabled"], "pc": ["pc", "enabled"]}
SWITCH_MN = {"auto_read": "Чухал биш мэйлийг өөрөө уншсан болгох", "chats": "Viber, Messenger, Discord мэдэгдэл",
             "followup": "Хариулсны дараа үргэлжлүүлэн сонсох", "coach": "English coach", "pc": "Компьютер удирдах"}


def _switches():
    from . import coach, pc
    return {"auto_read": bool(CFG.get("auto_actions")), "chats": source_enabled("app_notifications"),
            "followup": _followup() > 0, "coach": coach.enabled(), "pc": pc.enabled()}


@app.post("/api/settings/switch")
async def settings_switch(b: dict):
    name, on = b.get("name"), bool(b.get("on"))
    if name not in SWITCHES:
        raise HTTPException(404)
    _wrap(set_config_value, SWITCHES[name], on)
    journal.add("system", SWITCH_MN[name] + (": асаав" if on else ": унтраав"), who="Та")
    if name == "chats" and on and not DEMO:
        from .connectors import notifications
        notifications.start()
        asyncio.create_task(engine.run_cycle())
    if name == "auto_read" and on and not DEMO:
        asyncio.create_task(engine.read_sorted())
    return _switches()


@app.post("/api/system/{action}")
def system_action(action: str):
    from . import desktop
    if action == "config":
        if os.name == "nt":
            os.startfile(str(HOME / "config.yaml"))
    elif action == "setup":
        desktop.run_setup()
    elif action == "folder":
        if os.name == "nt":
            os.startfile(str(HOME))
    elif action == "restart":
        import subprocess
        from .config import python_exe
        subprocess.Popen([python_exe(), "-m", "terre", "--restart"], cwd=str(ROOT))
        LOOP.call_later(0.5, lambda: os._exit(0))
    else:
        raise HTTPException(404)
    return {"ok": True}


# ======================= Шинэчлэлт =======================
_update_task = None


@app.get("/api/update")
def update_get():
    return updater.summary()


@app.post("/api/update/check")
async def update_check():
    await _awrap(asyncio.to_thread(updater.check))
    return updater.summary()


@app.post("/api/update/{mode}")
async def update_run(mode: str):
    """apply — шинэчлэх, rollback — өмнөх хувилбар руу буцах. Явцыг GET /api/update-ээс харна."""
    global _update_task
    prep = {"apply": updater.prepare, "rollback": updater.prepare_rollback}.get(mode)
    if not prep:
        raise HTTPException(404)
    if DEMO:
        raise HTTPException(400, "Please leave demo mode first.")
    if updater.busy() or (_update_task and not _update_task.done()):
        raise HTTPException(400, "An update is already running.")
    updater._say("downloading" if mode == "apply" else "testing")      # самбар хуучин төлөвийг уншихаас сэргийлнэ
    _update_task = asyncio.create_task(_run_update(prep))
    return {"ok": True}


async def _run_update(prep):
    try:
        job = await asyncio.to_thread(prep)
        if not job:
            return
        # Мэйл шалгаж, зөөж байгаа мөчид таслахгүй: мөчлөг дуусахыг хүлээж, шинэ мөчлөг эхлүүлэхгүй
        async with engine._cycle_lock:
            p = await asyncio.to_thread(updater.launch, job, CFG["server"]["port"])
            while p.poll() is None:              # энд ихэвчлэн TED зогсоно; "No" дарсан бол helper өөрөө дуусна
                await asyncio.sleep(.5)
            if updater.busy():
                raise RuntimeError("the installer stopped unexpectedly")
    except Exception as e:
        log.warning("Шинэчлэлт: %s", e)
        updater.fail(e)


@app.get("/api/audio")
def audio():
    if not voice.BRIEFING_MP3.exists():
        raise HTTPException(404, "Дуу хараахан үүсээгүй")
    return FileResponse(voice.BRIEFING_MP3, media_type="audio/mpeg")
