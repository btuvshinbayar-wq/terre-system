"""TED-ийг нэг товчоор шинэчлэх (Систем таб → Update TED).

Дараалал — алхам бүр өмнөхөө бүтэн дуусгасны дараа л эхэлнэ:
  1. GitHub-аас шинэ хувилбарыг түр хавтаст татаж, файл бүрийн агуулгыг GitHub-ийн хэштэй тулгана.   [TED өөрөө]
  2. Шинэ кодыг тусдаа, жинхэнэ өгөгдөлд хүрэхгүйгээр ачаалж үзнэ. Алдаатай бол энд зогсоно.          [TED өөрөө]
  3. Windows зөвшөөрөл асууна (Program Files руу бичих тул). "No" гэвэл юу ч өөрчлөгдөхгүй.           [helper]
  4. TED-ийг зогсоож, хуучныг _previous болгоод шинийг нь тавина.                                     [install, админ]
  5. TED асаж, хариу өгөхийг хүлээнэ. 90 секундэд асахгүй бол хуучныг буцааж тавина.                  [install + helper]

Аюулгүй байдал: админ эрхтэй хэсэг нь зөвхөн Program Files дахь ӨӨРИЙН файлаас (энэ файл) ажиллаж, зөвхөн өөрийн app
хавтаст бичнэ. Хуулсан файлуудын хэш таарахгүй бол суулгахгүй. Тохиргоо, өгөгдөлд (%APPDATA%) хүрэхгүй.

helper/install хэсэг нь `pythonw -I updater.py <горим> <аргумент>` гэж дангаараа ажилладаг тул энд дээд түвшинд
зөвхөн стандарт сан импортолно.
"""
import base64
import hashlib
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import time

REPO, BRANCH = "btuvshinbayar-wq/terre-system", "main"
API, RAW, ZIP = "https://api.github.com", "https://raw.githubusercontent.com", "https://codeload.github.com"
DIRS = ("terre", "web")
FILES = ("README.md", "config.example.yaml", "requirements.txt")
APP = pathlib.Path(__file__).resolve().parent.parent
STATE_FILE = "_update.json"                 # app дотор: зөвхөн админ бичнэ, бүгд уншина
MAX_ZIP = 80_000_000
HEALTH_SECONDS = 90
IS_WIN = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ======================= Нийтлэг =======================
def _write_json(path, data):
    tmp = pathlib.Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:             # Windows: нөгөө тал яг уншиж байна
            time.sleep(.1)
    os.replace(tmp, path)


def _read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _wanted(rel):
    top = rel.split("/", 1)[0]
    return (top in DIRS and "/" in rel and "__pycache__" not in rel.split("/")) or rel in FILES


def _files(root):
    """Шинэчлэлд хамаарах файлууд: {харьцангуй зам: бүтэн зам}. Холбоос (symlink) дагахгүй."""
    root, out = pathlib.Path(root), {}
    for top in DIRS:
        for dp, dn, fn in os.walk(root / top, followlinks=False):
            dn[:] = [d for d in dn if d != "__pycache__" and not os.path.islink(os.path.join(dp, d))]
            for f in fn:
                p = pathlib.Path(dp) / f
                if not p.is_symlink():
                    out[p.relative_to(root).as_posix()] = p
    for f in FILES:
        if (root / f).is_file() and not (root / f).is_symlink():
            out[f] = root / f
    return out


def digest(root):
    h = hashlib.sha256()
    for rel, p in sorted(_files(root).items()):
        h.update(rel.encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def changelog(root=APP):
    try:
        return json.loads((pathlib.Path(root) / "terre" / "changelog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def version(root=APP):
    log = changelog(root)
    return log[0]["version"] if log else "?"


def _port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


def _answers(port):
    """TED-ийн сервер HTTP хариу өгч байгаа эсэх (нэвтрээгүй бол 401 — энэ ч ажиллаж байна гэсэн үг)."""
    import http.client
    try:
        c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=4)
        c.request("GET", "/")
        return c.getresponse().status < 500
    except (OSError, http.client.HTTPException):
        return False


# ======================= 4–5: солих (админ эрхтэй ажиллана) =======================
def _retry(fn, *a, seconds=20):
    """Антивирус, Explorer файлыг түр барьж байж болно — хэсэг оролдоно."""
    end = time.time() + seconds
    while True:
        try:
            return fn(*a)
        except OSError:
            if time.time() > end:
                raise
            time.sleep(.5)


def _swap(app, src, dst):
    """app дахь одоогийнхыг dst руу, src дахийг app руу. Дундаа алдаа гарвал эхний байдалд нь буцаана."""
    done = []
    dst.mkdir(parents=True, exist_ok=True)
    try:
        for name in DIRS + FILES:
            if not (src / name).exists():
                continue
            if (app / name).exists():
                _retry(os.rename, app / name, dst / name)
                done.append((dst / name, app / name))
            _retry(os.rename, src / name, app / name)
            done.append((app / name, src / name))
    except OSError:
        for a, b in reversed(done):
            _retry(os.rename, a, b)
        raise


def install(app, a):
    """a: {mode: update|rollback, staging, digest, pid, port, nonce}. Явцаа app/_update.json-д бичнэ."""
    app = pathlib.Path(app)
    new, prev, tmp = app / "_new", app / "_previous", app / "_swap"

    def say(state, msg=""):
        _write_json(app / STATE_FILE, {"nonce": a["nonce"], "state": state, "msg": msg, "ts": time.time()})

    try:
        say("preparing")
        for d in (new, tmp):
            if d.exists():
                shutil.rmtree(d)
        if a["mode"] == "rollback":
            if not (prev / "terre" / "__main__.py").exists():
                raise RuntimeError("no previous version")
            os.rename(prev, new)
        else:
            for rel, p in _files(a["staging"]).items():
                q = new / rel
                q.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, q)
            if digest(new) != a["digest"] or not (new / "terre" / "__main__.py").exists():
                raise RuntimeError("downloaded files changed or are incomplete")
        say("stopping")
        _stop(a.get("pid"), a["port"])
    except Exception as e:                              # TED-д хараахан хүрээгүй эсвэл зөвхөн зогсоосон
        if a["mode"] == "rollback" and new.exists() and not prev.exists():
            os.rename(new, prev)
        say("failed", f"{type(e).__name__}: {e}")
        return False
    try:
        say("installing")
        _swap(app, new, tmp)
    except Exception as e:
        if a["mode"] == "rollback" and not prev.exists():
            os.rename(new, prev)
        say("failed", f"{type(e).__name__}: {e}")
        return False
    say("swapped")                                      # helper TED-ийг асаана
    end = time.time() + HEALTH_SECONDS
    while time.time() < end:
        if _answers(a["port"]):
            if prev.exists():
                shutil.rmtree(prev, ignore_errors=True)
            if not prev.exists():
                os.rename(tmp, prev)                    # дараа нь буцах боломжтой өмнөх хувилбар
            shutil.rmtree(new, ignore_errors=True)
            say("done")
            return True
        time.sleep(1)
    say("reverting")                                    # helper асаагүй TED-ийг зогсооно
    time.sleep(3)
    try:
        _swap(app, tmp, new)
        if a["mode"] == "rollback" and not prev.exists():
            os.rename(new, prev)
        say("reverted", "the new version did not start")
    except Exception as e:
        say("failed", f"{type(e).__name__}: {e}")
    return False


def _stop(pid, port):
    import signal
    if pid:
        try:
            os.kill(int(pid), signal.SIGTERM)           # Windows дээр TerminateProcess
        except OSError:
            pass
    end = time.time() + 20
    while _port_open(port):
        if time.time() > end:
            raise RuntimeError("TED did not stop")
        time.sleep(.3)


# ======================= 3: зөвшөөрөл асуух, TED-ийг дахин асаах (энгийн эрхээр) =======================
class Cancelled(Exception):
    pass


def _pack(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).decode()


def _writable(app):
    probe = pathlib.Path(app) / f"_probe{os.getpid()}"
    try:
        probe.write_text("x")
        probe.unlink()
        return True
    except OSError:
        return False


class _Elevated:
    """UAC-аар зөвшөөрөл авч ажиллуулсан процесс. poll() — subprocess.Popen шиг."""
    def __init__(self, exe, args, cwd):
        import ctypes
        from ctypes import wintypes as w

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR),
                        ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE),
                        ("lpIDList", ctypes.c_void_p), ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
                        ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        shell.ShellExecuteExW.argtypes, shell.ShellExecuteExW.restype = [ctypes.POINTER(Info)], w.BOOL
        self.k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        self.k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
        i = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb="runas", lpFile=str(exe),      # NOCLOSEPROCESS | NOASYNC
                 lpParameters=subprocess.list2cmdline(args), lpDirectory=str(cwd), nShow=0)
        if not shell.ShellExecuteExW(ctypes.byref(i)):
            err = ctypes.get_last_error()
            raise Cancelled() if err == 1223 else OSError(f"Windows error {err}")
        self.h, self._dword = i.hProcess, w.DWORD

    def poll(self):
        import ctypes
        if self.k.WaitForSingleObject(self.h, 0) != 0:
            return None
        code = self._dword()
        self.k.GetExitCodeProcess(self.h, ctypes.byref(code))
        return code.value


def _python(app=APP):
    """Program Files дахь pythonw (зөвхөн админ өөрчилж чадна) — байхгүй бол одоогийнх."""
    p = pathlib.Path(app).parent / "python" / "pythonw.exe"
    return str(p) if p.exists() else sys.executable


def helper(app, a):
    """TED-ээс тусдаа ажиллана: TED зогссон ч үргэлжилнэ. Явцыг a["status"] (өгөгдлийн хавтас) руу бичнэ."""
    app, child, log = pathlib.Path(app), None, None

    def say(state, msg=""):
        _write_json(a["status"], {**a["info"], "state": state, "msg": msg, "ts": time.time()})

    def start(*extra):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONHOME"}
        return subprocess.Popen([a["python"], "-m", "terre", "--restart", *extra], cwd=str(app), env=env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW)

    args = {k: a[k] for k in ("mode", "staging", "digest", "pid", "port", "nonce")}
    cmd = ["-I", str(app / "terre" / "updater.py"), "install", _pack(args)]
    log = open(pathlib.Path(a["status"]).with_name("start.log"), "ab")
    say("permission")
    try:
        need_admin = IS_WIN and not _writable(app)
        proc = _Elevated(a["python"], cmd, app.parent) if need_admin else \
            subprocess.Popen([a["python"], *cmd], cwd=str(app.parent), creationflags=NO_WINDOW)
    except Cancelled:
        return say("cancelled")
    except OSError as e:
        return say("failed", str(e))

    seen, deadline = None, time.time() + HEALTH_SECONDS + 180
    while time.time() < deadline:
        ended = proc.poll() is not None                 # файлыг уншихаас ӨМНӨ — сүүлчийн төлөвийг алдахгүй
        s = _read_json(app / STATE_FILE)
        st = s.get("state") if s.get("nonce") == a["nonce"] else None
        if st and st != seen:
            seen = st
            if st == "swapped":
                say("restarting")
                child = start("--updated")
            elif st == "reverting":
                say("reverting")
                if child and child.poll() is None:
                    child.kill()
            elif st in ("done", "reverted", "failed"):
                break
            else:
                say(st)
        if ended:
            break
        time.sleep(.3)
    if seen == "done":
        return say("done")
    if not _answers(a["port"]):                         # ямар ч тохиолдолд TED асаалттай үлдэнэ
        if child and child.poll() is None:
            child.kill()
            child.wait(10)
        start()
    say("reverted" if seen == "reverted" else "failed", _read_json(app / STATE_FILE).get("msg", ""))


# ======================= 1–2: шалгах, татах, турших (TED-ийн дотор) =======================
def _dir():
    from .config import DATA
    d = DATA / "update"
    d.mkdir(exist_ok=True)
    return d


def status():
    return _read_json(_dir() / "status.json")


BUSY = ("downloading", "testing", "permission", "preparing", "stopping", "installing", "restarting", "reverting")


def busy():
    s = status()
    return s.get("state") in BUSY and time.time() - s.get("ts", 0) < 600


def _say(state, msg="", **info):
    _write_json(_dir() / "status.json", {**info, "state": state, "msg": msg, "ts": time.time()})


def installed():
    return (APP / "installed.flag").exists()


def previous():
    p = APP / "_previous"
    return version(p) if (p / "terre" / "__main__.py").exists() else None


def _get(url, **kw):
    import requests
    r = requests.get(url, timeout=30, headers={"User-Agent": "TED-updater", **kw.pop("headers", {})}, **kw)
    if r.status_code in (403, 429) and "rate limit" in r.text.lower():
        raise RuntimeError("GitHub is limiting requests. Please try again in an hour.")
    if r.status_code == 404:
        raise RuntimeError("TED's code was not found on GitHub. Is the repository private now?")
    r.raise_for_status()
    return r


def _blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _same(path, sha):
    """Суулгасан файл GitHub дахтай ижил эсэх (Windows дээрх git мөрийн төгсгөлийг CRLF болгосон байж болно)."""
    try:
        data = pathlib.Path(path).read_bytes()
    except OSError:
        return False
    return _blob(data) == sha or _blob(data.replace(b"\r\n", b"\n")) == sha


def _tree(sha):
    t = _get(f"{API}/repos/{REPO}/git/trees/{sha}?recursive=1").json()
    if t.get("truncated"):
        raise RuntimeError("file list is incomplete")
    return {e["path"]: e["sha"] for e in t["tree"] if e["type"] == "blob" and _wanted(e["path"])}


LAST = {"checked": 0, "available": False}


def check():
    """GitHub дээр шинэ зүйл байгаа эсэх. Зөвхөн програмын файлыг тулгана (баримт бичгийн өөрчлөлт хамаарахгүй)."""
    sha = _get(f"{API}/repos/{REPO}/commits/{BRANCH}").json()["sha"]
    tree = _tree(sha)
    changed = [p for p, h in tree.items() if p.split("/")[0] in DIRS and not _same(APP / p, h)]
    out = {"checked": time.time(), "available": bool(changed), "sha": sha, "files": len(changed), "latest": version(), "news": []}
    if changed:
        log = _get(f"{RAW}/{REPO}/{sha}/terre/changelog.json").json()
        have = {e["version"] for e in changelog()}
        out.update(latest=log[0]["version"], date=log[0].get("date", ""), news=[e for e in log if e["version"] not in have])
    LAST.clear()
    LAST.update(out)
    return out


def _unpack(blob, tree, dest):
    """Zip-ээс зөвхөн хэрэгтэй файлыг, GitHub-ийн хэштэй нь тулгаж задлана."""
    import io
    import zipfile
    left = dict(tree)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for i in z.infolist():
            rel = i.filename.split("/", 1)[1] if "/" in i.filename else ""
            if i.is_dir() or rel not in left:
                continue
            data = z.read(i)
            if _blob(data) != left.pop(rel):
                raise RuntimeError(f"{rel}: the download is damaged")
            p = dest / rel                              # rel нь GitHub-ийн жагсаалтад байгаа нэр
            if ".." in pathlib.PurePosixPath(rel).parts:
                raise RuntimeError("unsafe file name")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
    if left:
        raise RuntimeError(f"{len(left)} files are missing in the download")


_PROBE = """
import importlib, json, os, sys
sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1])
bad = {}
for m in sys.argv[2].split(","):
    try: importlib.import_module(m)
    except BaseException as e: bad[m] = f"{type(e).__name__}: {e}"
print("RESULT" + json.dumps(bad))
"""


def _import_errors(root):
    """root дахь бүх модулийг тусдаа процесст, түр хоосон өгөгдөлтэйгээр ачаалж үзнэ → {модуль: алдаа}."""
    import tempfile
    mods = [".".join(pathlib.PurePosixPath(r).with_suffix("").parts) for r in _files(root) if r.endswith(".py")]
    mods = sorted(m for m in mods if not m.endswith(("__init__", "__main__")))
    home = tempfile.mkdtemp(prefix="ted-update-")
    try:
        env = {**os.environ, "TERRE_HOME": home, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        py = pathlib.Path(_python()).with_name("python.exe")          # хариуг нь уншихын тулд консолтой хувилбар (цонхгүй)
        r = subprocess.run([str(py) if IS_WIN and py.exists() else _python(), "-c", _PROBE, str(root), ",".join(mods)], capture_output=True, timeout=240, env=env,
                           cwd=home, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        line = next((x for x in r.stdout.decode("utf-8", "replace").splitlines() if x.startswith("RESULT")), None)
        return json.loads(line[6:]) if line else {"python": r.stderr.decode("utf-8", "replace")[-300:] or "no answer"}
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_new(staging):
    """Шинэ хувилбарын алдаа. Одоогийнхонд ч ачаалагддаггүй модулийг (суулгаагүй нэмэлт сан) тооцохгүй."""
    if not (staging / "web" / "index.html").exists() or not changelog(staging):
        return "the new version is incomplete"
    bad = _import_errors(staging)
    if bad:
        old = _import_errors(APP)
        bad = {m: e for m, e in bad.items() if m not in old}
    return "; ".join(f"{m}: {e}" for m, e in list(bad.items())[:3])


def prepare():
    """1, 2-р алхам. Амжилттай бол helper-т өгөх мэдээлэл, үгүй бол алдаа шиднэ."""
    if not installed():
        raise RuntimeError("This copy runs from the source folder. Use git pull instead.")
    info = {"mode": "update", "from": version()}
    _say("downloading", **info)
    new = check()
    if not new["available"]:
        _say("idle", **info)
        return None
    info["to"] = new["latest"]
    base = _dir()
    for old in base.glob("staging-*"):
        shutil.rmtree(old, ignore_errors=True)
    blob = _get(f"{ZIP}/{REPO}/zip/{new['sha']}").content
    if len(blob) > MAX_ZIP:
        raise RuntimeError("the download is too large")
    staging = base / f"staging-{new['sha'][:12]}"
    _unpack(blob, _tree(new["sha"]), staging)
    _say("testing", **info)
    err = test_new(staging)
    if err:
        raise RuntimeError(f"The new version failed its test, so nothing was changed. {err}")
    return {"mode": "update", "staging": str(staging), "digest": digest(staging), "info": info}


def prepare_rollback():
    p = previous()
    if not installed() or not p:
        raise RuntimeError("There is no previous version to go back to.")
    info = {"mode": "rollback", "from": version(), "to": p}
    _say("testing", **info)
    err = test_new(APP / "_previous")
    if err:
        raise RuntimeError(f"The previous version failed its test, so nothing was changed. {err}")
    return {"mode": "rollback", "staging": "", "digest": "", "info": info}


def launch(job, port):
    """helper-ийг эхлүүлнэ. Үүнээс хойш TED-ийг зогсоож, дахин асаана."""
    import secrets
    a = {**job, "pid": os.getpid(), "port": int(port), "nonce": secrets.token_hex(8), "python": _python(),
         "status": str(_dir() / "status.json")}
    _say("permission", **job["info"])
    flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen([_python(), "-I", str(APP / "terre" / "updater.py"), "helper", _pack(a)], cwd=str(APP.parent),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=flags, start_new_session=not IS_WIN)


def fail(e):
    s = status()
    _say("failed", str(e)[:400], **{k: s[k] for k in ("mode", "from", "to") if k in s})


def summary():
    """Самбарт: одоогийн хувилбар, шинэ байгаа эсэх, явц."""
    log = changelog()
    return {"version": log[0]["version"] if log else "?", "date": log[0].get("date", "") if log else "",
            "can_update": installed(), "previous": previous(), **{k: LAST.get(k) for k in ("available", "checked", "latest", "news")},
            "job": status()}


if __name__ == "__main__":
    _mode, _args = sys.argv[1], json.loads(base64.urlsafe_b64decode(sys.argv[2]))
    if _mode == "install":
        sys.exit(0 if install(APP, _args) else 1)
    if _mode == "helper":
        helper(APP, _args)
