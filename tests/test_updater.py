"""Шинэчлэлтийг эхнээс нь дуустал: хуурамч GitHub, түр хавтаст суулгасан жинхэнэ TED процесс.
Windows (эсвэл Wine) дээр админ эрх асуух замаар нь явна."""
import hashlib
import http.server
import io
import json
import os
import pathlib
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile

import pytest

from terre import updater

ROOT = pathlib.Path(__file__).resolve().parent.parent
WIN = os.name == "nt"
SKIP = shutil.ignore_patterns("__pycache__", "ted-head.*")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class GitHub:
    """releases[sha] = {зам: агуулга}. Сүүлчийнх нь main."""
    def __init__(self):
        self.files, self.sha, self.damage = {}, "", False
        gh = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                body = gh.reply(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                self.wfile.write(body or b"{}")
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def publish(self, root):
        self.files = {k: p.read_bytes() for k, p in updater._files(root).items()}
        self.files["docs/notes.md"] = b"not part of the app"
        self.sha = hashlib.sha1(repr(sorted((k, hashlib.sha1(v).digest()) for k, v in self.files.items())).encode()).hexdigest()

    def reply(self, path):
        if "/commits/" in path:
            return json.dumps({"sha": self.sha}).encode()
        if "/git/trees/" in path:
            return json.dumps({"tree": [{"path": k, "type": "blob", "sha": updater._blob(v)} for k, v in self.files.items()]}).encode()
        if path.endswith("changelog.json"):
            return self.files["terre/changelog.json"]
        if "/zip/" in path:
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                for k, v in self.files.items():
                    z.writestr("repo-x/" + k, v + b"#" if self.damage and k == "terre/engine.py" else v)
                z.writestr("repo-x/../../evil.py", "x")
            return b.getvalue()


class Installed:
    def __init__(self, tmp, gh):
        # TED_TEST_HOME: дотроо python\\pythonw.exe-тэй бэлэн хавтас өгвөл суулгасан TED-тэй яг ижил бүтэц дээр шалгана
        self.home = pathlib.Path(os.environ.get("TED_TEST_HOME") or tmp / "Terre System")
        self.app, self.gh, self.port = self.home / "app", gh, free_port()
        exe = self.home / "python" / "pythonw.exe"
        self.make(self.app)
        (self.app / "installed.flag").write_text("")
        self.data = tmp / "AppData" / "Terre System"
        self.data.mkdir(parents=True)
        (self.data / "config.yaml").write_text(
            f'language: "en"\ndemo_mode: false\nserver: {{host: "127.0.0.1", port: {self.port}}}\n'
            'startup: {speak: false, open_browser: false}\nvoice: {enabled: false}\nfiles: {enabled: false}\n'
            'school_manager: {enabled: false}\ndesktop: {tray: false, hotkeys: false}\n# keep me\n', encoding="utf-8")
        self.env = {**os.environ, "APPDATA": str(tmp / "AppData"), "HOME": str(tmp)}
        self.env.pop("TERRE_HOME", None)
        self.p = subprocess.Popen([str(exe) if exe.exists() else sys.executable, "-m", "terre"], cwd=self.app, env=self.env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.wait(lambda: self.get(), 60)

    def make(self, dst, version=None, **edits):
        """Репогийн кодоос туршилтын хувилбар үүсгэнэ."""
        for d in updater.DIRS:
            shutil.copytree(ROOT / d, dst / d, ignore=SKIP, copy_function=shutil.copyfile)
        for f in updater.FILES:
            shutil.copy(ROOT / f, dst / f)
        u = dst / "terre" / "updater.py"
        s = u.read_text("utf-8")
        for name in ("https://api.github.com", "https://raw.githubusercontent.com", "https://codeload.github.com"):
            s = s.replace(name, self.gh.url)
        s = s.replace("HEALTH_SECONDS = 90", "HEALTH_SECONDS = 25")
        if WIN:
            s = s.replace("need_admin = IS_WIN and not _writable(app)", "need_admin = True")
        u.write_text(s, "utf-8")
        if version:
            c = dst / "terre" / "changelog.json"
            c.write_text(json.dumps([{"version": version, "date": "2027-01-01", "en": ["New"], "mn": ["Шинэ"]}] + json.loads(c.read_text("utf-8")),
                                    ensure_ascii=False), "utf-8")
        for rel, text in edits.items():
            p = dst / "terre" / (rel + ".py")
            p.write_text(p.read_text("utf-8") + text, "utf-8")
        return dst

    def req(self, path, body=None):
        tok = (self.data / "data" / "dashboard_token").read_text().strip()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"x-terre-token": tok, "Content-Type": "application/json"},
                                   data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(r, timeout=30) as x:
            return json.loads(x.read())

    def get(self):
        try:
            return self.req("/api/update")
        except (OSError, ValueError, urllib.error.URLError):
            return None

    def wait(self, fn, seconds):
        end = time.time() + seconds
        while time.time() < end:
            r = fn()
            if r:
                return r
            time.sleep(.3)
        log = self.data / "data" / "terre.log"
        raise AssertionError("timeout: " + json.dumps(self.get()) + "\n" + (log.read_text("utf-8")[-1500:] if log.exists() else "no log"))

    def run(self, mode="apply"):
        self.req(f"/api/update/{mode}", {})
        return self.wait(lambda: (u := self.get()) and u["job"].get("state") not in updater.BUSY and u, 150)

    def stop(self):
        # Шинэчлэлтийн дараах TED өөр процесс байдаг тул портоор нь биш, өөрөөр нь унтраалгана
        try:
            pid = int((self.data / "data" / "pid").read_text())
            os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError):
            pass
        self.p.kill()


@pytest.fixture(scope="module")
def ted(tmp_path_factory):
    gh = GitHub()
    t = Installed(tmp_path_factory.mktemp("ted"), gh)
    yield t
    t.stop()


def test_1_same_version(ted, tmp_path):
    ted.gh.publish(ted.app)
    r = ted.req("/api/update/check", {})
    assert r["available"] is False and r["can_update"] and r["previous"] is None


def test_2_git_line_endings_are_not_an_update(ted):
    p = ted.app / "terre" / "health.py"
    raw = p.read_bytes()
    p.write_bytes(raw.replace(b"\n", b"\r\n"))
    assert ted.req("/api/update/check", {})["available"] is False
    p.write_bytes(raw)


def test_3_broken_code_is_never_installed(ted, tmp_path):
    ted.gh.publish(ted.make(tmp_path / "n", "9.0.0", engine="\nimport no_such_module\n"))
    r = ted.run()
    assert r["job"]["state"] == "failed" and "no_such_module" in r["job"]["msg"] and r["version"] == updater.version(ROOT)
    assert ted.p.poll() is None                            # TED огт зогсоогүй


def test_4_damaged_download(ted, tmp_path):
    ted.gh.publish(ted.make(tmp_path / "n", "9.1.0"))
    ted.gh.damage = True
    r = ted.run()
    ted.gh.damage = False
    assert r["job"]["state"] == "failed" and "damaged" in r["job"]["msg"] and ted.p.poll() is None


def test_5_update(ted, tmp_path):
    (ted.app / "web" / "old-file.txt").write_text("stale")
    ted.gh.publish(ted.make(tmp_path / "n", "9.2.0"))
    c = ted.req("/api/update/check", {})
    assert c["available"] and c["latest"] == "9.2.0" and [n["version"] for n in c["news"]] == ["9.2.0"]
    r = ted.run()
    assert (r["job"]["state"], r["version"], r["previous"]) == ("done", "9.2.0", updater.version(ROOT)), r["job"]
    assert not (ted.app / "web" / "old-file.txt").exists() and (ted.app / "installed.flag").exists()
    assert "# keep me" in (ted.data / "config.yaml").read_text("utf-8")
    assert not list(ted.home.rglob("evil.py")) and not (ted.app / "_new").exists() and not (ted.app / "_swap").exists()
    ted.wait(lambda: any("9.2.0" in i["title"] for i in ted.req("/api/journal")["items"]), 30)
    assert ted.req("/api/update/check", {})["available"] is False


def test_6_version_that_does_not_start_is_reverted(ted, tmp_path):
    n = ted.make(tmp_path / "n", "9.3.0")
    m = n / "terre" / "__main__.py"
    m.write_text("raise SystemExit('boom')\n" + m.read_text("utf-8"), "utf-8")
    ted.gh.publish(n)
    r = ted.run()
    r = ted.wait(lambda: (u := ted.get()) and u["job"]["state"] == "reverted" and u, 60)
    assert r["version"] == "9.2.0" and r["previous"] == updater.version(ROOT)


def test_7_go_back(ted):
    r = ted.run("rollback")
    assert (r["job"]["state"], r["version"], r["previous"]) == ("done", updater.version(ROOT), "9.2.0"), r["job"]
    r = ted.run("rollback")
    assert (r["job"]["state"], r["version"], r["previous"]) == ("done", "9.2.0", updater.version(ROOT)), r["job"]


def test_changelog():
    log = updater.changelog(ROOT)
    v = [tuple(map(int, e["version"].split("."))) for e in log]
    assert v == sorted(set(v), reverse=True)
    assert all(e["en"] and len(e["en"]) == len(e["mn"]) and len(e["date"]) == 10 for e in log)


def test_permission_refused_changes_nothing(tmp_path, monkeypatch):
    def no(*a): raise updater.Cancelled()
    monkeypatch.setattr(updater, "IS_WIN", True)
    monkeypatch.setattr(updater, "_writable", lambda app: False)
    monkeypatch.setattr(updater, "_Elevated", no)
    (tmp_path / "app").mkdir()
    st = tmp_path / "status.json"
    updater.helper(tmp_path / "app", {"mode": "update", "staging": "", "digest": "", "pid": 0, "port": 1, "nonce": "n",
                                      "status": str(st), "python": "x", "info": {"to": "2"}})
    assert json.loads(st.read_text())["state"] == "cancelled" and list((tmp_path / "app").iterdir()) == []
