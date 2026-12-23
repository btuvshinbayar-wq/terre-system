"""Тестүүд TED-ийн жинхэнэ өгөгдөлд хүрэхгүй: түр хавтас, хуурамч Gemini, хуурамч эх сурвалж."""
import logging
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp(prefix="ted-test-")
os.environ["TERRE_HOME"] = HOME
os.environ.pop("GEMINI_API_KEY", None)
sys.path.insert(0, str(ROOT))
(pathlib.Path(HOME) / "config.yaml").write_text(f"""
language: "en"
demo_mode: false
auto_actions: true
server: {{host: "127.0.0.1", port: 8765}}
gemini: {{api_key: "", model: "gemini-2.5-flash", fast_model: "gemini-2.5-flash-lite"}}
files: {{enabled: false, root: "{(pathlib.Path(HOME) / 'files').as_posix()}"}}
school_manager: {{enabled: false}}
sources:
  other_mail:
    - {{name: "Gmail 2", enabled: true, provider: gmail, email: "me@gmail.test", imap_host: "localhost", imap_port: 9993}}
""", encoding="utf-8")
logging.disable(logging.CRITICAL)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    from terre import coach, engine, files, pc, reminders, store, stt, talk  # noqa: F401
    assert coach.enabled()
    for t in ("items", "aliases", "activity", "tasks", "kv", "examples", "coach_said", "coach_cards", "coach_done", "reminders", "voice_learned"):
        store._db.execute(f"DELETE FROM {t}")
    store._db.commit()
    engine._sync_checked.clear()
    engine._sched_fail.clear()
    talk.clear()
    pc._waiting.clear()
    pc.LAST_FILES.clear()
    monkeypatch.setattr(files, "scan", lambda: (0, 0))
    yield
