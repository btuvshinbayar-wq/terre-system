"""TED-ийн гол мөчлөг: эх сурвалжуудаас татах -> ангилах -> (зөвшөөрөгдсөн бол) шийдэх -> хадгалах."""
import asyncio
import datetime
import inspect
import json
import logging
import time

from . import brain, demo, files, health, journal, learn, notify, store, tasks, voice
from .config import CFG, DEMO, now, source_enabled

log = logging.getLogger("terre.engine")
STATE = {"briefing": "", "calendar": [], "metrics": [], "errors": [], "last_run": None, "macro_log": [],
         "sm_state": None, "sm_running": False, "day_report_day": None}
MAX_TRIAGE_PER_CYCLE = 30
_cycle_lock = asyncio.Lock()


def _connector(source):
    if source == "gmail":
        from .connectors import gmail as m
    elif source == "outlook":
        from .connectors import outlook as m
    elif source == "telegram":
        from .connectors import telegram as m
    elif source == "imap":
        from .connectors import imap_mail as m
    elif source in ("viber", "discord", "messenger"):
        from .connectors import notifications as m
    else:
        raise RuntimeError(f"{source}-д энэ үйлдэл дэмжигдэхгүй")
    return m


async def _call(fn, *args):
    if inspect.iscoroutinefunction(fn):
        return await fn(*args)
    return await asyncio.to_thread(fn, *args)


async def _safe(label, fn, errors, default, health_name=None):
    try:
        r = await _call(fn)
        health.ok(health_name or label)
        return r
    except Exception as e:
        log.warning("%s: %s", label, e)
        errors.append(f"{label}: {e}")
        health.err(health_name or label, e)
        return default


async def fetch_messages(errors):
    if DEMO:
        return demo.messages()
    items = []
    if source_enabled("gmail"):
        from .connectors import gmail
        items += await _safe("Gmail", gmail.fetch_unread, errors, [])
    if source_enabled("outlook"):
        from .connectors import outlook
        items += await _safe("Outlook", outlook.fetch_unread, errors, [])
    from .connectors import imap_mail
    if imap_mail.accounts():
        items += await _safe("Бусад мэйл", imap_mail.fetch_unread, errors, [])
    if source_enabled("telegram"):
        from .connectors import telegram
        items += await _safe("Telegram", telegram.fetch_unread, errors, [])
    if source_enabled("google_chat"):
        from .connectors import gchat
        items += await _safe("Google Chat", gchat.fetch_recent, errors, [])
    if source_enabled("app_notifications"):
        from .connectors import notifications
        items += await _safe("Viber · Discord · Messenger", notifications.fetch_recent, errors, [])
    return items


async def fetch_calendar(errors):
    if DEMO:
        return demo.calendar()
    ev = []
    if source_enabled("google_calendar"):
        from .connectors import gcal
        ev += await _safe("Google Calendar", gcal.today_events, errors, [])
    if source_enabled("outlook"):
        from .connectors import outlook
        ev += await _safe("Outlook Calendar", outlook.today_events, errors, [])
    return sorted(ev, key=lambda e: ("0" if e["time"] == "Өдөржин" else e["time"]))


async def fetch_metrics(errors):
    """School Manager-ийн төлөв + тоон үзүүлэлт."""
    if DEMO:
        # Демо горимд School Manager-ийн зохиомол өгөгдөл харуулахгүй
        STATE["sm_state"], STATE["sm_running"] = None, False
        return []
    if not sm_enabled():
        return []
    from .connectors import school_manager as sm
    state = await _safe("School Manager", sm.fetch_state, errors, None)
    STATE["sm_state"], STATE["sm_running"] = state, bool(state and state.get("running"))
    return sm.metrics_from(state)


def sm_enabled():
    return bool(CFG.get("school_manager", {}).get("enabled"))


def commands():
    from . import actions
    out = list(actions.commands())
    if DEMO or sm_enabled():
        from .connectors import school_manager as sm
        out += sm.commands()
    return out


def command_context():
    """Тушаал ойлгоход Gemini-д өгөх өгөгдөл (самбар, дуу, Telegram бүгд ижлийг ашиглана)."""
    from . import agenda
    st = STATE.get("sm_state") or {}
    s = st.get("summary") or {}
    return {"teachers": st.get("teachers", []), "plans": st.get("plans", [])[:80], "today": now().date().isoformat(),
            "evaluations": st.get("evaluations", [])[:120], "observations": st.get("observations", [])[:80],
            "curriculum_teachers": st.get("curriculum_teachers", []),
            "sm_summary": {k: s.get(k) for k in ("teachers", "notes", "plans", "curriculum", "observations")} if s else {},
            "work": agenda.for_prompt()}


async def _check_mail():
    await run_cycle()
    u, p = store.by_status(["urgent"], 50), store.by_status(["pending"], 50)
    from .config import EN
    if EN():
        say = f"Mail checked. {len(u)} urgent, {len(p)} waiting for your reply."
        if u:
            say += f" The most urgent: {u[0].get('summary', '')}"
    else:
        say = f"Мэйл шалгалаа. Яаралтай {len(u)}, таны хариу хүлээж буй {len(p)} мессеж байна."
        if u:
            say += f" Хамгийн яаралтай нь: {u[0].get('summary', '')}"
    return {"log": [say], "say": say}


async def save_attachments(item, errors):
    if DEMO or not files.cfg().get("attachments", True) or item["source"] not in ("gmail", "outlook", "imap"):
        return 0
    try:
        got = await _call(_connector(item["source"]).download_attachments, item)
        return sum(1 for name, data in got if files.save_attachment(name, data, item.get("sender", ""), item.get("received")))
    except Exception as e:
        errors.append(f"Хавсралт ({item['source']}): {e}")
        return 0


async def _auto_act(it, t, errors):
    """Ангиллаас төлөв гаргаж, зөвшөөрсөн бол чухал бишийг уншсан болгоно."""
    if t.get("action") == "archive":      # эзний дүрэм: чухал биш мэйлийг архивлахгүй, зөвхөн уншсан болгоно
        t["action"] = "mark_read"
    status = {"auto": "auto", "approve": "pending", "urgent": "urgent"}[t["category"]]
    if status == "auto" and CFG.get("auto_actions") and t["action"] != "none" and not DEMO:
        try:
            await _call(_connector(it["source"]).apply_action, it, t["action"])
            status = "auto_done"
        except Exception as e:
            errors.append(f"Автомат үйлдэл ({it['source']}): {e}")
    return status


async def _after_triage(it, t, status, errors):
    """Журнал, даалгавар."""
    if status == "auto_done":
        journal.add("archive", f"Уншсан болгов: {it.get('sender')} — {it.get('subject')}"[:200],
                    t.get("reason", ""), undo={"type": "msg_status", "item": it["id"], "prev": "auto"})
    if status != "auto":
        for tid in tasks.from_triage(it, t):
            tk = tasks.get(tid)
            journal.add("task", f"Даалгавар үүсгэв: {tk['title']}" + (f" (хугацаа {tk['due']})" if tk.get("due") else ""),
                        tk.get("source_label", ""), undo={"type": "task", "id": tid, "delete": True})


async def rescan_security():
    """1.2.1-ээс өмнө “чухал биш” гэж ангилагдсан дансны аюулгүй байдлын мэйлийг нэг удаа яаралтай руу гаргана."""
    if learn.kv_get("security_rescan_v1"):
        return 0
    since, n = (now() - datetime.timedelta(days=7)).isoformat(), 0
    for it in store.by_status(["auto", "auto_done"], 500):
        if (it.get("received") or "") >= since and brain.is_security(it):
            t = brain._security(it, {"category": "auto"})
            store.update(it["id"], status="urgent", category="urgent", action="none", reason=t["reason"])
            n += 1
    learn.kv_set("security_rescan_v1", "1")
    if n:
        journal.add("mail", f"Дансны аюулгүй байдлын {n} мэйлийг яаралтай хэсэгт гаргав", "Та өөрөө хийсэн эсэхээ шалгаарай")
    return n


async def read_sorted():
    """“Чухал биш мэйлийг өөрөө уншсан болгох”-ыг асаахад аль хэдийн ангилсныг нь ч мөн уншсан болгоно."""
    async with _cycle_lock:
        for it in store.by_status(["auto"], 200):
            if it.get("action") != "mark_read":
                continue
            errs = []
            status = await _auto_act(it, {"category": "auto", "action": "mark_read"}, errs)
            if status == "auto_done":
                store.update(it["id"], status=status)
                await _after_triage(it, it, status, errs)
            elif errs:
                log.info("%s", errs[0])


MAX_RETRIAGE = 5


async def _retriage(errors):
    """Gemini тасарсан үед түр ангилсан мессежийг дахин ангилна → (шинээр яаралтай болсон, Gemini одоо ч тасарсан эсэх).
    Эзэн аль хэдийн хөндсөн мессежид хүрэхгүй (store.to_retriage)."""
    urgent, fails, worked, failed = [], 0, False, []
    for item in store.to_retriage(20):
        t = await asyncio.to_thread(brain.triage, item)
        if t.pop("provisional", False):
            fails += 1
            failed.append(item)
            if fails >= 2 and not worked:         # Gemini одоо ч ажиллахгүй байна
                break
            continue
        worked = True
        now_item = store.get(item["id"])
        if not now_item or now_item["updated"] != item["updated"]:      # энэ хооронд эзэн өөрөө шийдсэн
            continue
        meta = {k: v for k, v in item["meta"].items() if k != "retriage"}
        status = await _auto_act(item, t, errors)
        store.update(item["id"], meta=json.dumps(meta, ensure_ascii=False), status=status,
                     **{k: t.get(k) or "" for k in ("category", "summary", "reason", "action", "draft")})
        await _after_triage(item, t, status, errors)
        if status == "urgent" and item["status"] != "urgent":
            urgent.append({**item, **t})
    if worked:      # Gemini ажиллаж байхад ч бүтэхгүй байгаа мессежийг 5 удаагийн дараа түр ангиллаар нь үлдээнэ
        for item in failed:
            n = int(item["meta"].get("retriage") or 0) + 1
            meta = {k: v for k, v in item["meta"].items() if k != "retriage"}
            store.set_meta(item["id"], meta if n >= MAX_RETRIAGE else {**meta, "retriage": n})
    return urgent, bool(failed) and not worked


_sync_checked = {}          # item id -> сүүлд шалгасан хугацаа
SYNC_PER_CYCLE = 20


async def _sync_handled():
    """Утас, вэбээс аль хэдийн хариулсан эсвэл зөөсөн мессежийг TED-ийн нээлттэй жагсаалтаас хаана.
    Зөвхөн УНШСАН мессежийг хаахгүй — та хариулах ёстой хэвээр. Чадахгүй эх сурвалж (Viber, Messenger…) хэвээр үлдэнэ."""
    items = [i for i in store.by_status(["urgent", "pending"], 300)
             if i["source"] in ("gmail", "outlook", "imap", "telegram") and not i["meta"].get("sync_off")]
    for k in set(_sync_checked) - {i["id"] for i in items}:
        _sync_checked.pop(k)
    items = sorted(items, key=lambda i: _sync_checked.get(i["id"], 0))[:SYNC_PER_CYCLE]
    by_src = {}
    for i in items:
        by_src.setdefault(i["source"], []).append(i)
    for src, its in by_src.items():
        try:
            got = await _call(_connector(src).check_handled, its)
        except Exception as e:                    # холболтын алдааг мэйл татах хэсэг мэдээлдэг
            log.info("Өөр төхөөрөмж дээр шийдсэнийг шалгаж чадсангүй (%s): %s", src, e)
            continue
        for i in its:
            _sync_checked[i["id"]] = time.time()
            why = got.get(i["id"])
            cur = store.get(i["id"]) if why else None
            if not cur or cur["status"] != i["status"]:
                continue
            store.update(i["id"], status="handled")
            journal.add("mail", f"{'Өөр төхөөрөмжөөс хариулсан' if why == 'replied' else 'Өөр төхөөрөмж дээр зөөсөн'}: "
                                f"{i.get('sender')} — {i.get('subject')}"[:200],
                        undo={"type": "msg_status", "item": i["id"], "prev": i["status"], "sync_off": True})


async def run_cycle():
    """Нэг удаагийн шалгалт. Шинэ яаралтай зүйлсийн жагсаалтыг буцаана."""
    async with _cycle_lock:
        errors = []
        items = await fetch_messages(errors)
        new_urgent = []
        fresh = [i for i in items if not store.exists(i["id"])]
        bl = set(blocked())
        if bl and not DEMO:
            for it in [i for i in fresh if sender_key(i) in bl]:
                await _handle_blocked(it, errors)
            fresh = [i for i in fresh if sender_key(i) not in bl]
        fresh = fresh[:MAX_TRIAGE_PER_CYCLE]
        down = False
        if not DEMO:
            await _sync_handled()
            again, down = await _retriage(errors)
            new_urgent += again
        fails = 1 if down else 0
        for it in fresh:
            # Gemini дараалан 2 удаа хариулаагүй бол үлдсэнийг хүлээлгэхгүй (хүсэлт бүр 90 сек хүртэл гацдаг)
            t = brain.provisional(it) if fails >= 2 else await asyncio.to_thread(brain.triage, it)
            if t.pop("provisional", False):
                fails += 1
                it["meta"] = {**it.get("meta", {}), "retriage": 0}
            else:
                fails = 0
            status = await _auto_act(it, t, errors)
            store.insert(it, t, status)
            await _after_triage(it, t, status, errors)
            if status != "auto":
                await save_attachments(it, errors)
            if status == "urgent":
                new_urgent.append({**it, **t})
        if DEMO:
            try:
                files.demo_seed()
                tasks.demo_seed()
                from . import organizer
                organizer.demo_seed()
            except Exception as e:
                log.warning("Демо өгөгдөл үүсгэж чадсангүй: %s", e)
        else:
            await _safe("Файл эмхлэгч", files.scan, errors, (0, 0))
            for t in await asyncio.to_thread(tasks.check_followups):
                journal.add("task", f"Хариу ирлээ → хаав: {t['title']}")
        from . import search
        await _safe("Файлын хайлт", lambda: search.index_once(), errors, 0)
        STATE["calendar"] = await fetch_calendar(errors)
        STATE["metrics"] = await fetch_metrics(errors)
        STATE["errors"] = errors
        STATE["last_run"] = now().isoformat()
        log.info("Мөчлөг: %d шинэ, %d яаралтай, %d алдаа", len(fresh), len(new_urgent), len(errors))
        for u in new_urgent:
            notify.urgent(u)
        return new_urgent


def _sm_brief():
    st = STATE.get("sm_state")
    if not st:
        return "School Manager-ийн өгөгдөл олдсонгүй" if sm_enabled() else None
    s = st["summary"]
    ag = st.get("agenda") or {}
    return {"absent_teachers": s["teachers"]["absent"],
            "overdue_plans_count": len(ag.get("overdue", s["plans"]["overdue"])),   # нэрийг уншихгүй, зөвхөн тоо
            "today_plans": [p["activity"] for p in ag.get("today", [])][:6],
            "upcoming_plans_7d": [f"{p['startDate']} {p['activity']}" for p in (ag.get("upcoming") or s["plans"]["upcoming"])][:6],
            "notes_this_month": s["notes"]["month"]}


async def make_briefing(speak=True):
    urgent = store.by_status(["urgent"], 5)
    pending = store.by_status(["pending"], 5)
    text = await asyncio.to_thread(
        brain.compose_briefing, STATE["calendar"],
        {**store.today_counts(), "files_today": files.stats(), "school_manager": _sm_brief(),
         "tasks_due_soon": [{"title": t["title"], "due": t["due"], "days_left": t.get("days_left")} for t in tasks.due_soon(2)][:6]},
        urgent, pending, STATE["metrics"], STATE["errors"],
    )
    STATE["briefing"] = text
    await voice.speak(text, play=speak)
    return text


# ---------- Самбараас ирэх үйлдлүүд ----------
async def send(item_id, body, who="Та"):
    item = store.get(item_id)
    if not item:
        raise KeyError(item_id)
    track = None
    handoff = item["source"] in ("viber", "discord", "messenger") or (item.get("meta") or {}).get("chat")
    if not DEMO:
        if (item.get("meta") or {}).get("chat"):
            # Google Chat-ийн мэдэгдлийн мэйл: мэйлээр хариулбал Chat-д очихгүй — хуулж, Chat-ийг нээнэ
            from .connectors import notifications
            track = await asyncio.to_thread(notifications.handoff, body, "https://chat.google.com/")
        else:
            track = await _call(_connector(item["source"]).send_reply, item, body)
    learn.record_draft(item, item.get("draft") or "", body)
    store.update(item_id, status="sent", draft=body)
    if handoff:
        journal.add("mail", f"Хариуг хуулж, программыг нээв: {item.get('sender')} — {item.get('subject')}"[:200], body[:300], who=who)
        return {"handoff": True}
    journal.add("mail", f"Хариу илгээв: {item.get('sender')} — {item.get('subject')}"[:200], body[:300], who=who)
    if isinstance(track, dict) and (CFG.get("tasks") or {}).get("follow_up", True) and item["source"] in ("gmail", "outlook", "imap"):
        tasks.add_followup(item, track)
    return {"handoff": False}


async def apply(item_id, who="Та"):
    item = store.get(item_id)
    prev = item["status"]
    if item.get("action") == "archive":      # хуучин ангилал: архивлахгүй, уншсан болгоно
        item["action"] = "mark_read"
        store.update(item_id, action="mark_read")
    if not DEMO and item["action"] and item["action"] != "none":
        res = await _call(_connector(item["source"]).apply_action, item, item["action"])
        if isinstance(res, dict) and res.get("archived_id"):
            store.update(item_id, meta=__import__("json").dumps({**item["meta"], **res}, ensure_ascii=False))
    store.update(item_id, status="auto_done")
    journal.add("archive", f"{'Архивлав' if item['action'] == 'archive' else 'Шийдэв'}: {item.get('sender')} — {item.get('subject')}"[:200],
                undo={"type": "msg_status", "item": item_id, "prev": prev, "unarchive": item["action"] == "archive"}, who=who)


def dismiss(item_id, who="Та"):
    item = store.get(item_id)
    store.update(item_id, status="dismissed")
    journal.add("mail", f"Алгасав: {item.get('sender')} — {item.get('subject')}"[:200],
                undo={"type": "msg_status", "item": item_id, "prev": item["status"]}, who=who)


# ---------- Мэйлийн нэмэлт үйлдлүүд: уншсан, устгах, блоклох ----------
class _Skip(Exception):
    pass


BLOCK_KEY = "blocked_senders"


def blocked():
    try:
        return json.loads(learn.kv_get(BLOCK_KEY, "[]")) or []
    except ValueError:
        return []


def _save_blocked(lst):
    learn.kv_set(BLOCK_KEY, json.dumps(sorted(set(lst)), ensure_ascii=False))


def sender_key(item):
    """Блоклох түлхүүр: мэйл хаяг (байхгүй бол илгээгчийн нэр)."""
    return ((item.get("meta") or {}).get("from_addr") or item.get("sender") or "").strip().lower()


def _merge_meta(item_id, item, res):
    if isinstance(res, dict) and res:
        store.update(item_id, meta=json.dumps({**item["meta"], **res}, ensure_ascii=False))


async def mark_read(item_id, who="Та"):
    item = store.get(item_id)
    if not item:
        raise KeyError(item_id)
    if not DEMO and item["source"] != "gchat":      # Google Chat-д "уншсан" тэмдэглэх API байхгүй — зөвхөн TED-д
        mod = _connector(item["source"])
        await _call(getattr(mod, "mark_read", None) or (lambda it: mod.apply_action(it, "mark_read")), item)
    store.update(item_id, status="read")
    journal.add("mail", f"Уншсан болгов: {item.get('sender')} — {item.get('subject')}"[:200],
                undo={"type": "msg_action", "item": item_id, "prev": item["status"], "revert": "mark_unread"}, who=who)


async def trash(item_id, who="Та"):
    item = store.get(item_id)
    if not item:
        raise KeyError(item_id)
    if not DEMO:
        mod = _connector(item["source"])
        if not hasattr(mod, "trash"):
            raise RuntimeError("Энэ эх сурвалжийн мессежийг устгах боломжгүй (зөвхөн мэйл)")
        _merge_meta(item_id, item, await _call(mod.trash, item))
    store.update(item_id, status="trashed")
    journal.add("mail", f"Хогийн сав руу зөөв: {item.get('sender')} — {item.get('subject')}"[:200],
                undo={"type": "msg_action", "item": item_id, "prev": item["status"], "revert": "untrash"}, who=who)


async def block(item_id, who="Та"):
    item = store.get(item_id)
    if not item:
        raise KeyError(item_id)
    key = sender_key(item)
    if not key:
        raise RuntimeError("Илгээгчийн хаяг тодорхойгүй")
    trashed = False
    if not DEMO:
        mod = _connector(item["source"]) if item["source"] != "gchat" else None
        if mod is None:
            pass
        elif hasattr(mod, "trash"):
            _merge_meta(item_id, item, await _call(mod.trash, item))
            trashed = True
        else:
            await _call(getattr(mod, "mark_read", None) or (lambda it: mod.apply_action(it, "mark_read")), item)
    _save_blocked(blocked() + [key])
    store.update(item_id, status="blocked")
    journal.add("mail", f"Блоклов: {key}"[:200],
                "Цаашид энэ илгээгчийн мэйлийг TED автоматаар хогийн сав руу зөөнө",
                undo={"type": "msg_action", "item": item_id, "prev": item["status"],
                      "revert": "untrash" if trashed else "mark_unread", "unblock": key}, who=who)
    return key


# Эдгээрт TED гадна талд юу ч өөрчилдөггүй (зөвхөн өөрийн жагсаалтаас хасдаг) тул буцаахдаа ч зөвхөн төлөвөө сэргээнэ
LOCAL_ONLY = ("gchat", "viber", "discord", "messenger")


async def _revert(item, how):
    """Үйлдлийг ЖИНХЭНЭ мэйл дээр буцаана. Чадахгүй бол алдаа — журнал худлаа "буцаалаа" гэж хэлэхгүй."""
    if DEMO or item["source"] in LOCAL_ONLY:
        return
    fn = getattr(_connector(item["source"]), how, None)
    if not fn:
        raise RuntimeError(f"{item['source']}: энэ үйлдлийг TED буцааж чадахгүй. Программ дээр нь өөрөө буцаана уу")
    res = await _call(fn, item)
    if isinstance(res, dict) and res:
        alias = res.pop("id_alias", None)
        _merge_meta(item["id"], item, res)
        if alias:
            store.add_alias(alias, item["id"])


async def revert_auto_read(item):
    """TED (эсвэл “Хийх” товч) уншсан болгосон мэйлийг дахин уншаагүй болгоно."""
    if item["status"] == "auto_done" and item.get("action") == "mark_read":
        await _revert(item, "mark_unread")


async def revert_msg_action(u):
    """journal.undo-оос дуудагдана."""
    item = store.get(u["item"])
    if item and u.get("revert"):
        await _revert(item, u["revert"])
    if u.get("unblock"):
        _save_blocked([b for b in blocked() if b != u["unblock"]])
    if item:
        store.update(u["item"], status=u["prev"])


def _undo_of(source):
    return "untrash" if source in ("gmail", "outlook", "imap") else "mark_unread"


async def _handle_blocked(it, errors):
    """Блоклосон илгээгчийн шинэ мэйл: Gemini-д илгээхгүй (токен хэмнэнэ), хогийн сав руу зөөнө."""
    try:
        if it["source"] == "gchat":
            raise _Skip()
        mod = _connector(it["source"])
        if hasattr(mod, "trash"):
            res = await _call(mod.trash, it)
            if isinstance(res, dict):
                it["meta"] = {**it.get("meta", {}), **res}
        else:
            await _call(getattr(mod, "mark_read", None) or (lambda x: mod.apply_action(x, "mark_read")), it)
    except _Skip:
        pass
    except Exception as e:
        errors.append(f"Блоклосон мэйл ({it['source']}): {e}")
        return
    store.insert(it, {"category": "auto", "summary": f"{it.get('sender')}: {it.get('subject')}", "reason": "Блоклосон илгээгч",
                      "action": "none", "draft": ""}, "blocked")
    journal.add("mail", f"Блоклосон илгээгчийн мэйлийг хогийн сав руу зөөв: {it.get('sender')} — {it.get('subject')}"[:200],
                who="TED", undo={"type": "msg_action", "item": it["id"], "prev": "auto", "revert": _undo_of(it["source"])})


async def sm_plan_status(plan_id, status="биелсэн", who="Та"):
    """School Manager-ийн төлөвлөгөөний төлөвийг id-аар солино (самбарын «Яаралтай» хэсгээс)."""
    from .connectors import school_manager as sm
    if not sm.is_running():
        await asyncio.to_thread(sm.start)
    r = await asyncio.to_thread(sm.call, "set_plan_status", {"id": plan_id, "status": status})
    undo = (r or {}).pop("undo", None)
    journal.add("sm", f"School Manager: «{(r or {}).get('activity', '')}» → {status}"[:200], who=who,
                undo={"type": "sm", "action": undo["action"], "params": undo["params"]} if undo else None)
    try:   # самбарын жагсаалтыг шууд шинэчилнэ
        STATE["sm_state"] = await asyncio.to_thread(sm.fetch_state)
    except Exception:
        pass
    return r


def promote(item_id, draft):
    item = store.get(item_id)
    learn.record_triage(item, "хариу шаардлагатай (эзэн зассан)")
    store.update(item_id, status="pending", draft=draft)
    journal.add("learn", f"Ангилал засав → хариу бичих: {item.get('subject')}"[:200],
                "TED дараа ижил төрлийн мэйлийг ингэж ангилна", undo={"type": "msg_status", "item": item_id, "prev": item["status"]})


# ---------- School Manager тушаал ----------
async def run_command(name, params, who="Та"):
    entry = {"time": now().strftime("%H:%M"), "macro": name, "params": params, "who": who}
    try:
        from . import actions
        if name in actions.NAMES:
            if name == "Мэйл шалгах":
                r = await _check_mail()
            elif DEMO:
                r = {"log": [f"✓ {name} (демо: жинхэнэ үйлдэл хийгээгүй)"]}
            else:
                r = await asyncio.to_thread(actions.run, name, params, files.root())
            entry["log"], entry["say"] = r["log"], r.get("say", "")
            if r.get("file"):
                files.register_generated(r["file"], "Google Drive")
            if name != "Мэйл шалгах":
                journal.add("system", name, " ".join(r["log"])[:300], undo=r.get("undo"), who=who)
        elif DEMO:
            await asyncio.sleep(1.2)
            shown = ", ".join(f"{k}: {v}" for k, v in params.items() if v) or "параметргүй"
            entry["log"] = [f"→ School Manager: {name} ({shown})", "✓ Амжилттай (демо: жинхэнэ өгөгдөлд хүрээгүй)"]
            journal.add("sm", f"School Manager: {name}", shown, who=who)
        else:
            from .connectors import school_manager as sm
            r = await asyncio.to_thread(sm.run_command, name, params, files.root())
            entry["log"] = r["log"]
            if r.get("file"):
                files.register_generated(r["file"], "School Manager")
            journal.add("sm", f"School Manager: {name}", " ".join(entry["log"])[:300], undo=r.get("undo"), who=who)
        entry["ok"] = True
    except Exception as e:
        entry.update(ok=False, log=[str(e)])
    STATE["macro_log"] = ([entry] + STATE["macro_log"])[:20]
    if who != "Хуваарь":
        from . import talk
        talk.ran(name, params, entry)
    if entry["ok"] and not DEMO:
        errs = []
        STATE["metrics"] = await fetch_metrics(errs)
    return entry


async def start_school_manager():
    if DEMO:
        return {"ok": True}
    from .connectors import school_manager as sm
    await asyncio.to_thread(sm.start)
    STATE["metrics"] = await fetch_metrics([])
    return {"ok": True}


async def day_report(force=False):
    from . import dayreport
    rep = await asyncio.to_thread(dayreport.build, STATE["calendar"])
    STATE["day_report_day"] = rep["date"]
    if not force:
        notify.day_report(rep)
    return rep


def _hm(v, default="08:30"):
    """"17:30" → (17, 30). YAML хашилтгүй 17:30-ыг 1050 гэсэн тоо болгож уншдаг тул түүнийг ч ойлгоно."""
    try:
        h, m = divmod(v, 60) if isinstance(v, int) else (int(x) for x in str(v).split(":")[:2])
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except (TypeError, ValueError):
        pass
    log.warning("Хуваарийн цаг буруу: %r → %s", v, default)
    return _hm(default)


def last_due(at, n=None):
    """Энэ хуваарийн хамгийн сүүлд болох ёстой байсан мөч (өнөөдөр, цаг нь болоогүй бол өчигдөр)."""
    n = n or now()
    h, m = _hm(at)
    d = n.replace(hour=h, minute=m, second=0, microsecond=0)
    return d if d <= n else d - datetime.timedelta(days=1)


def _sched_missed(key, at, n=None):
    """Сүүлд хийснээс хойш хуваарьт цаг нь өнгөрсөн эсэх. Компьютер унтарсан, унтаа байсан ч дараа нь нөхнө.
    Анх удаа харж буй хуваарийг одооноос эхэлж тоолно (асмагцаа гэнэт ажиллуулахгүй)."""
    n = n or now()
    raw = learn.kv_get("sched:" + key)
    if not raw:
        learn.kv_set("sched:" + key, n.isoformat())
        return False
    return datetime.datetime.fromisoformat(raw) < last_due(at, n)


def _sched_done(key, n=None):
    learn.kv_set("sched:" + key, (n or now()).isoformat())


_sched_fail = {}            # key -> (дараалсан алдааны тоо, дахин оролдох хугацаа)
SCHED_RETRY = (600, 1800)   # 10 мин, 30 мин — дараа нь тухайн удаагийнхыг алгасаж мэдэгдэнэ


async def _run_job(job):
    key = "sm:" + job["command"]
    fails, wait = _sched_fail.get(key, (0, 0))
    if time.time() < wait or not _sched_missed(key, job.get("at")):
        return
    log.info("Хуваарьт тушаал: %s", job["command"])
    r = await run_command(job["command"], job.get("params") or {}, who="Хуваарь")
    if r["ok"]:
        _sched_fail.pop(key, None)
        _sched_done(key)
    elif fails < len(SCHED_RETRY):
        _sched_fail[key] = (fails + 1, time.time() + SCHED_RETRY[fails])
    else:
        _sched_fail.pop(key, None)
        _sched_done(key)
        from .config import EN
        why = " ".join(r["log"])[:150]
        journal.add("system", f"Хуваарьт ажил бүтсэнгүй: {job['command']}", why, who="Хуваарь")
        if EN():
            from . import i18n
            notify.info("Scheduled job failed", f"{i18n.command_for_ui({'name': job['command']}).get('title') or job['command']}: {why}")
        else:
            notify.info("Хуваарьт ажил бүтсэнгүй", f"{job['command']}: {why}")


_update_next = 0


async def _check_update():
    """Өдөрт нэг удаа шинэ хувилбар байгаа эсэхийг хараад нэг л удаа мэдэгдэнэ. Өөрөө суулгахгүй."""
    global _update_next
    from . import updater
    if DEMO or time.time() < _update_next or (CFG.get("update") or {}).get("auto_check", True) is False or not updater.installed():
        return
    _update_next = time.time() + 86400
    try:
        r = await asyncio.to_thread(updater.check)
    except Exception as e:
        _update_next = time.time() + 3600
        log.info("Шинэ хувилбар шалгаж чадсангүй: %s", e)
        return
    if r["available"] and learn.kv_get("update_notified") != r["sha"]:
        learn.kv_set("update_notified", r["sha"])
        from .config import EN
        notify.info("TED update available" if EN() else "TED-ийн шинэ хувилбар гарлаа",
                    f"Version {r['latest']}. Open System → Update TED." if EN() else f"{r['latest']} хувилбар. Систем → Update TED.", "/#system")


async def reminder_loop():
    """Сануулга, таймер: 2 секунд тутам шалгаж, цаг нь болмогц дуугаар + мэдэгдлээр хэлнэ."""
    from . import reminders
    await asyncio.sleep(12)                  # асмагц алгассан сануулгыг өглөөний мэндчилгээтэй зэрэг хэлэхгүй
    while True:
        try:
            for r in reminders.due():
                await ring(r)
        except Exception:
            log.exception("Сануулга алдаа")
        await asyncio.sleep(2)


async def ring(r):
    from . import reminders
    text = reminders.say(r)
    notify.reminder({"timer": "Timer", "alarm": "Alarm"}.get(r["kind"], "Reminder") if reminders.EN() else "Сануулга", text)
    STATE["rang"] = {"id": r["id"], "text": text, "ts": time.time()}
    for _ in range(40):                      # TED өөрөө ярьж байвал дуустал нь
        if not voice.SPEAKING["on"]:
            break
        await asyncio.sleep(.5)
    for _ in range(3 if r["kind"] != "reminder" else 1):
        await asyncio.to_thread(wake_beep)
    await voice.speak(text, path=voice.DATA / "remind.mp3")


def wake_beep():
    from . import wake
    wake._beep(1400, 160)
    wake._beep(1800, 160)


async def scheduler_loop():
    """Хуваарьт ажлууд: өдрийн тайлан, даалгаврын сануулга, School Manager-ийн тушаалууд."""
    from . import dayreport
    started = time.time()
    while True:
        await asyncio.sleep(30)
        try:
            if dayreport.due_now(STATE.get("day_report_day")) and not (dayreport.get() or {}).get("items"):
                await day_report()
            elif dayreport.due_now(STATE.get("day_report_day")):
                STATE["day_report_day"] = now().strftime("%Y-%m-%d")
            remind_at = (CFG.get("tasks") or {}).get("remind_at", "08:30")
            if last_due(remind_at).date() == now().date() and _sched_missed("remind", remind_at):
                _sched_done("remind")
                soon = tasks.due_soon(1)
                if soon:
                    notify.tasks_due(soon)
        except Exception:
            log.exception("Хуваарьт ажил алдаа")
        if time.time() - started > 300:
            await _check_update()
        if DEMO or not sm_enabled() or time.time() - started < 120:      # асах үеийн ачааллыг өнгөрөөнө
            continue
        for job in CFG.get("school_manager", {}).get("schedule") or []:
            try:
                await _run_job(job)
            except Exception:
                log.exception("Хуваарьт тушаал алдаа")
