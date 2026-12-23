"""Ярих: Microsoft Edge-ийн үнэгүй TTS (API түлхүүргүй) -> mp3 -> тоглуулах. Англи эсвэл монгол хоолой (config: language)."""
import asyncio
import logging
import re

from .config import CFG, DATA

log = logging.getLogger("terre.voice")
BRIEFING_MP3 = DATA / "briefing.mp3"
ALERT_MP3 = DATA / "alert.mp3"
SPEAKING = {"on": False, "text": ""}   # самбар дээрх реакторын анимацад


def enabled():
    return bool(CFG.get("voice", {}).get("enabled"))


_MN = re.compile(r"[А-Яа-яЁёӨөҮү][А-Яа-яЁёӨөҮү0-9\s,.:“”\"'-]*[А-Яа-яЁёӨөҮү]|[А-Яа-яЁёӨөҮү]")


def split_languages(text):
    """“Sir, a reminder: яам руу залгах.” → [("en", "Sir, a reminder:"), ("mn", "яам руу залгах.")]. Англи хоолой кирилл үсэг уншдаггүй."""
    out, at = [], 0
    for m in _MN.finditer(text):
        out += [("en", text[at:m.start()]), ("mn", m[0])]
        at = m.end()
    out.append(("en", text[at:]))
    return [(k, s.strip()) for k, s in out if re.search(r"\w", s)]


async def synth(text, path):
    import edge_tts
    from .config import EN
    v = CFG.get("voice", {}) or {}
    parts = split_languages(text) if EN() else []
    if any(k == "mn" for k, _ in parts):           # холимог өгүүлбэр: хэсэг бүрийг хэлнийх нь хоолойгоор (mp3-г залгахад болно)
        names = {"en": v.get("name_en", "en-GB-RyanNeural"), "mn": v.get("name_mixed", "mn-MN-BataaNeural")}
        data = b""
        for k, s in parts:
            async for c in edge_tts.Communicate(s, names[k]).stream():
                if c["type"] == "audio":
                    data += c["data"]
        with open(path, "wb") as f:
            f.write(data)
        return
    # Англи горимд англи хоолой (Британи эр хоолой — JARVIS маягийн), монгол горимд монгол хоолой
    voice = v.get("name_en", "en-GB-RyanNeural") if EN() else v.get("name", "mn-MN-YesuiNeural")
    await edge_tts.Communicate(text, voice).save(str(path))


async def speak(text, path=BRIEFING_MP3, play=True):
    if not enabled() or not text:
        return
    try:
        await synth(text, path)
        from . import health
        health.ok("Дуу")
        if play:
            from playsound3 import playsound
            SPEAKING.update(on=True, text=text)
            await asyncio.to_thread(playsound, str(path))
    except Exception as e:
        log.warning("Дуу гаргаж чадсангүй: %s", e)
        from . import health
        health.err("Дуу", e)
    finally:
        SPEAKING["on"] = False
