"""كاميرات المراقبة (أكثر من وحدة): قائمة في الإعدادات، ولكل كاميرا CameraService خاص.

- settings["cameras"]: [{id, name, host, port, quality, enabled}]. بدون أي كلمة مرور.
- الدخول لكل كاميرا في keyring: المفتاح camera:<id> (JSON فيه user وpassword).
- وحدة مختارة تظهر في الواجهة، والبث المباشر لها بس. الباقي صور ثابتة جاهزة للتبديل.
- كل شي هنا يشتغل في خيط التطبيق (ما عدا on_change من خيوط الكاميرا)."""
import datetime
import json
import os
import re
import threading

import camera as camera_mod
from core import clock_text
from settings import app_dir

MAX_CAMERAS = 8
DEFAULT_PORT = 2020          # منفذ ONVIF شائع، وإذا رُفض نجرب المنافذ المعروفة
QUALITIES = ("sub", "main")
LIVE_LIMIT = 180             # البث المباشر يرجع صورة ثابتة بعد 3 دقائق
STILL_MAX_AGE = 60           # إظهار النافذة: صورة جديدة إذا القديمة أقدم من دقيقة
RECORD_MAX = 2 * 3600        # التسجيل يوقف ويحفظ بنفسه بعد ساعتين (لو انسي شغال)
SNAP_KEEP = 500              # لقطات السجل: نخلي آخر 500 (تقريباً 25 ميقا)
SNAP_NAME = re.compile(r"^\d{8}-\d{6}-\d{3}\.jpg$")


def snap_dir():
    """لقطات السجل: %APPDATA%\\Hatch\\snaps."""
    return os.path.join(app_dir(), "snaps")


_snap_lock = threading.Lock()
_last_snap = [""]


def snap_name(now=None):
    """اسم لقطة بالوقت (للترتيب). اسمين بنفس الجزء من الثانية؟ الثاني يزيد 1 مللي ثانية."""
    now = now or datetime.datetime.now()
    fmt = lambda t: t.strftime("%Y%m%d-%H%M%S-") + f"{t.microsecond // 1000:03d}.jpg"
    with _snap_lock:
        name = fmt(now)
        if name <= _last_snap[0]:              # نفس الجزء من الثانية، أو الساعة رجعت لورا
            last = datetime.datetime.strptime(_last_snap[0][:-4], "%Y%m%d-%H%M%S-%f")
            name = fmt(last + datetime.timedelta(milliseconds=1))
        _last_snap[0] = name
        return name


def snap_path(name):
    """مسار لقطة من اسمها، أو None إذا الاسم مو بالشكل المتوقع (ما نقرأ أي ملف ثاني)."""
    if not isinstance(name, str) or not SNAP_NAME.match(name):
        return None
    return os.path.join(snap_dir(), name)


def prune_snaps(keep=SNAP_KEEP, folder=None):
    folder = folder or snap_dir()
    try:
        names = sorted(n for n in os.listdir(folder) if SNAP_NAME.match(n))
    except OSError:
        return
    for n in names[:-keep] if keep else names:
        try:
            os.remove(os.path.join(folder, n))
        except OSError:
            pass


def record_dir():
    """مجلد التسجيلات: الفيديوهات › Hatch."""
    videos = os.path.join(os.path.expanduser("~"), "Videos")
    new = os.path.join(videos, "Hatch")
    from settings import move_once
    move_once(os.path.join(videos, "Garage Door"), new)
    return new


def record_path(name, now=None, folder=None):
    folder = folder or record_dir()
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .") or "كاميرا"
    stamp = (now or datetime.datetime.now()).strftime("%Y-%m-%d %H-%M-%S")
    path = os.path.join(folder, f"{safe} {stamp}.mp4")
    n = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{safe} {stamp} ({n}).mp4")
        n += 1
    return path


def default_name(n):
    return f"كاميرا {n}"


def clean_entry(e, n):
    """قيمة محفوظة → شكل مضبوط (ملف إعدادات قديم أو معدّل باليد)."""
    try:
        port = int(e.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    return {
        "id": str(e.get("id") or n),
        "name": str(e.get("name") or default_name(n))[:40],
        "host": str(e.get("host") or "").strip(),
        "port": port if 1 <= port <= 65535 else DEFAULT_PORT,
        "quality": e.get("quality") if e.get("quality") in QUALITIES else "sub",
        "enabled": bool(e.get("enabled", True)),
        "light": bool(e.get("light", False)),
    }


def migrate(settings, keyring, service):
    """من الإصدار 2.5 (كاميرا وحدة) إلى القائمة. يصير مرة وحدة."""
    if isinstance(settings["cameras"], list):
        settings["cameras"] = [clean_entry(e, i + 1) for i, e in enumerate(settings["cameras"])
                               if isinstance(e, dict)][:MAX_CAMERAS]
        return False
    if not str(settings["camera_host"] or "").strip():
        settings["cameras"] = []               # تثبيت جديد: ما فيه كاميرا لين تضيفها
        return True
    settings["cameras"] = [clean_entry({
        "id": "1", "name": default_name(1), "host": settings["camera_host"],
        "port": settings["camera_port"], "quality": settings["camera_quality"],
        "enabled": settings["camera_enabled"]}, 1)]
    old = keyring.get_password(service, "camera")
    if old and keyring.get_password(service, "camera:1") is None:
        keyring.set_password(service, "camera:1", old)
        try:
            keyring.delete_password(service, "camera")
        except Exception:
            pass
    return True


URL_RE_LIGHT = re.compile(r"^[a-z]+://", re.I)


class CameraHub:
    def __init__(self, settings, keyring, service, post, after, log, clock, factory=None):
        self.settings, self.keyring, self.service = settings, keyring, service
        self.post, self.after, self.log, self.clock = post, after, log, clock
        self.factory = factory or camera_mod.CameraService
        self.services = {}               # id → CameraService (للمفعّلة بس)
        self.login_open = None           # id الكاميرا اللي نافذة دخولها ظاهرة
        self.login_asked = set()         # طلعت نافذة الدخول لها مرة (الإلغاء ما يرجعها)
        self._paused = set()             # كاميرات وقّف المستخدم بثها (أو انتهى وقتها): تبقى صورة
        self._live_no = {}               # id → رقم آخر تشغيل بث (مؤقت الـ 3 دقائق لكل كاميرا)
        self._rec_no = {}                # id → رقم آخر تسجيل (مؤقت الحد الأعلى)
        self._clips = set()              # كاميرات تسجيلها الحالي مقطع تلقائي (بدون رسائل)
        self.on_record = lambda event, name, path, error: None   # started / saved / failed
        self.light_info = lambda cid: None   # حالة نور الكاميرا (من camlight)، None = ما فيه نور
        if migrate(settings, keyring, service):
            settings.save()

    # ---------- القائمة ----------
    def entries(self):
        return self.settings["cameras"]

    def entry(self, cid):
        return next((e for e in self.entries() if e["id"] == cid), None)

    def active(self):
        """الكاميرات المفعّلة اللي لها عنوان (بالترتيب)."""
        return [e for e in self.entries() if e["enabled"] and e["host"]]

    @property
    def selected(self):
        ids = [e["id"] for e in self.active()]
        sel = self.settings["camera_selected"]
        return sel if sel in ids else (ids[0] if ids else None)

    def current(self):
        cid = self.selected
        return self.services.get(cid) if cid else None

    # ---------- الدخول ----------
    def login(self, cid):
        try:
            data = json.loads(self.keyring.get_password(self.service, f"camera:{cid}") or "{}")
        except (ValueError, TypeError):
            data = {}
        return data.get("user", ""), data.get("password", "")

    def store_login(self, cid, user, password):
        key = f"camera:{cid}"
        if user or password:
            self.keyring.set_password(self.service, key,
                                      json.dumps({"user": user, "password": password}))
        else:
            try:
                self.keyring.delete_password(self.service, key)
            except Exception:
                pass

    def forget_login(self, cid):
        self.store_login(cid, "", "")
        self.store_light_login(cid, "")

    # كلمة مرور حساب التطبيق (للتحكم بنور الكاميرا): في keyring بس
    def light_login(self, cid):
        return self.keyring.get_password(self.service, f"light:{cid}") or ""

    def store_light_login(self, cid, password):
        key = f"light:{cid}"
        if password:
            self.keyring.set_password(self.service, key, password)
        else:
            try:
                self.keyring.delete_password(self.service, key)
            except Exception:
                pass

    def light_cams(self):
        """[(id, host, password)] للكاميرات المفعّلة اللي نورها مفعّل وكلمة مرورها محفوظة."""
        out = []
        for e in self.active():
            pw = self.light_login(e["id"]) if e.get("light") else ""
            if pw and not URL_RE_LIGHT.match(e["host"]):
                out.append((e["id"], e["host"], pw))
        return out

    def config(self, e):
        user, password = self.login(e["id"])
        return {"host": e["host"], "port": e["port"], "user": user, "password": password,
                "quality": e["quality"]}

    # ---------- مزامنة الخدمات مع الإعدادات ----------
    def sync(self, visible):
        wanted = {e["id"]: e for e in self.active()}
        for cid in list(self.services):
            if cid not in wanted:              # انحذفت أو انطفت
                old = self.services.pop(cid)
                if old.recording:
                    self._report(cid, *old.stop_recording())
                old.close()
                self.login_asked.discard(cid)
                if self.login_open == cid:
                    self.login_open = None
        for cid, e in wanted.items():
            svc = self.services.get(cid)
            if svc is None:
                svc = self.factory()
                svc.on_change = (lambda c=cid: self.post(("camera", c)))
                svc.on_saved = (lambda path, error, c=cid:
                                self.post(("call", self._report, (c, path, error), None)))
                self.services[cid] = svc
            if svc.configure(self.config(e)):
                self.login_asked.discard(cid)
                if self.login_open == cid:
                    self.login_open = None
                if visible:
                    svc.grab_still()

    def changed(self, cid):
        svc, e = self.services.get(cid), self.entry(cid)
        if not svc or not e:
            return
        port = svc.found_port
        if port and svc.config and port != e["port"]:
            svc.found_port = None
            e["port"] = port                  # نحفظ المنفذ اللي اشتغل
            svc.config["port"] = port         # بدون ما يعيد الاتصال
            self.settings.save()
            self.log.write("الكاميرا", "ui", "info", f"{e['name']}: منفذ ONVIF {port}")
        if svc.state == "auth" and cid not in self.login_asked and cid == self.selected:
            self.login_asked.add(cid)         # الكاميرا تطلب دخول: نافذة داخلية مرة وحدة
            self.login_open = cid
        if svc.state in ("live", "still"):
            self.login_asked.discard(cid)

    # ---------- للواجهة ----------
    def snapshot(self):
        active = self.active()
        if not active:
            return None, []
        tabs = []
        for e in active:
            svc = self.services.get(e["id"])
            tab = {"id": e["id"], "name": e["name"], "state": svc.state if svc else "idle",
                   "live": bool(svc and svc.live),
                   "rec": svc.recorder.started_at if svc and svc.recording else None,
                   "light": self.light_info(e["id"])}
            if svc:                            # وضع الكاميرات يعرضها كلها
                info = svc.info() or {}
                tab.update(error=info.get("error", ""), still=info.get("still"),
                           live_url=info.get("live_url"),
                           still_at=clock_text(info["still_at"]) if info.get("still_at") else "")
            tabs.append(tab)
        cid = self.selected
        svc = self.services.get(cid)
        info = dict(svc.info() or {}) if svc else {}
        if not info:
            return None, tabs
        info["still_at"] = clock_text(info["still_at"]) if info["still_at"] else ""
        info["id"] = cid
        info["name"] = self.entry(cid)["name"]
        info["light"] = self.light_info(cid)
        login = self.entry(self.login_open) if self.login_open else None
        info["login"] = bool(login)
        info["login_name"] = login["name"] if login else ""
        if login and self.login_open != cid:
            other = self.services.get(self.login_open)
            info["login_error"] = other.error if other else ""
        else:
            info["login_error"] = info.get("error", "")
        return info, tabs

    def action(self, action, visible, cid=None):
        """live / still / refresh / login / select (مع cid)."""
        if action == "select":
            if cid and cid != self.selected and any(e["id"] == cid for e in self.active()):
                old = self.current()
                if old and not old.recording:
                    old.set_live(False)       # البث للمختارة بس (إلا اللي تسجّل)
                self.settings["camera_selected"] = cid
                self.settings.save()
                svc = self.current()
                if svc and visible and svc.state in ("idle", "error") and not svc.still:
                    svc.grab_still()
            return
        sel = cid if cid in self.services else self.selected
        svc = self.services.get(sel) if sel else None
        if not svc:
            return
        if action == "login":
            self.login_open = sel
        elif action == "live" and visible:
            if svc.state == "auth":
                self.login_open = sel
            elif svc.set_live(True):
                no = self._live_no[sel] = self._live_no.get(sel, 0) + 1
                if self.settings["camera_live_limit"]:      # من الإعدادات؛ الافتراضي يبقى شغال
                    self.after(LIVE_LIMIT, lambda: self._live_timeout(sel, svc, no))
        elif action == "still":
            if svc.recording:                # تسجّل: البث يبقى (يوقف من زر التسجيل)
                return
            self._paused.add(sel)            # وقّفها بنفسه: ما نرجع نشغلها تلقائياً
            svc.set_live(False)
        elif action == "record":
            self.toggle_record(sel)
        elif action == "refresh":
            svc.grab_still()

    # ---------- التسجيل ----------
    def toggle_record(self, cid):
        svc = self.services.get(cid)
        e = self.entry(cid)
        if not svc or not e:
            return
        if svc.recording:
            self._report(cid, *svc.stop_recording())
            return
        self._clips.discard(cid)
        if svc.state == "auth":
            self.login_open = cid
            return
        path = record_path(e["name"])
        if not svc.start_recording(path):
            self.on_record("failed", e["name"], None, "ما قدر يبدأ التسجيل")
            return
        self._paused.discard(cid)
        no = self._rec_no[cid] = self._rec_no.get(cid, 0) + 1
        self.after(RECORD_MAX, lambda: self._record_timeout(cid, no))
        self.log.write(f"بدأ تسجيل {e['name']}", "camera", "info", os.path.basename(path))
        self.on_record("started", e["name"], path, "")

    def clip(self, seconds, cid=None):
        """فيديو قصير تلقائي (الباب انفتح من برا البرنامج). ما يقاطع تسجيل شغال."""
        cid = cid or self.selected
        svc, e = self.services.get(cid), self.entry(cid) if cid else None
        if not svc or not e or svc.recording or svc.state == "auth":
            return None
        path = record_path(f"{e['name']} - الباب انفتح")
        if not svc.start_recording(path):
            return None
        self._clips.add(cid)
        no = self._rec_no[cid] = self._rec_no.get(cid, 0) + 1
        self.after(seconds, lambda: self._record_timeout(cid, no))
        return path

    def _record_timeout(self, cid, no):
        svc = self.services.get(cid)
        if svc and svc.recording and self._rec_no.get(cid) == no:
            self._report(cid, *svc.stop_recording())

    def _report(self, cid, path, error):
        if not path and not error:
            return
        e = self.entry(cid)
        name = e["name"] if e else "الكاميرا"
        auto = cid in self._clips
        self._clips.discard(cid)
        self.log.write(f"مقطع {name}" if auto else f"تسجيل {name}", "camera", "ok" if path else "failed",
                       os.path.basename(path) if path else error)
        if not auto:                           # المقطع التلقائي في السجل بس، بدون رسائل
            self.on_record("saved" if path else "failed", name, path, error)

    def recording_since(self, cid):
        svc = self.services.get(cid)
        return svc.recorder.started_at if svc and svc.recording else None

    def _live_timeout(self, cid, svc, no):
        if no == self._live_no.get(cid) and svc.live and not svc.recording:
            self._paused.add(cid)
            svc.set_live(False)

    def submit_login(self, user, password, visible):
        cid, self.login_open = self.login_open, None
        if not cid or not self.entry(cid):
            return
        self.store_login(cid, str(user).strip()[:100], str(password)[:200])
        self.sync(visible)

    def cancel_login(self):
        self.login_open = None

    def auto_live(self, visible, mode, fresh=False):
        """البث المباشر هو الافتراضي: كل كاميرا ظاهرة في الوضع الحالي يشتغل بثها.
        fresh: النافذة ظهرت أو تغيّر الوضع، فنرجع نشغّل حتى اللي وقّفها المستخدم."""
        if fresh:
            self._paused.clear()
        if not visible:
            return
        if mode == "grid":
            cids = [e["id"] for e in self.active()]
        elif mode in ("main", "wide"):
            cids = [self.selected] if self.selected else []
        else:
            cids = []
        for cid in cids:
            svc = self.services.get(cid)
            if svc and not svc.live and cid not in self._paused and svc.state not in ("auth", "error"):
                self.action("live", visible, cid)

    # ---------- النافذة والباب ----------
    def shown(self):
        now = self.clock()
        for svc in self.services.values():
            at = svc.still_at
            if svc.state != "auth" and (at is None or now - at > STILL_MAX_AGE):
                svc.grab_still()

    def hidden(self):
        for svc in self.services.values():
            if not svc.recording:              # التسجيل يكمل والنافذة مخفية
                svc.set_live(False)            # ما يبقى بث والنافذة مخفية

    def can_snap(self):
        """فيه كاميرا مختارة تقدر تعطي لقطة؟"""
        svc = self.current()
        return bool(svc and svc.config and svc.state != "auth")

    def capture(self, name):
        """لقطة من الكاميرا المختارة باسم name (للسجل)."""
        path = snap_path(name)
        svc = self.current()
        if not path or not svc:
            return False
        return svc.snapshot_to(path, done=lambda p, ok: ok and prune_snaps())

    def door_moved(self):
        for svc in self.services.values():
            if not svc.live and svc.state != "auth":
                svc.grab_still()

    def close(self):
        for cid, svc in list(self.services.items()):
            if svc.recording:                  # نقفل الملف صح قبل الخروج
                self._report(cid, *svc.stop_recording())
            svc.close()
        self.services.clear()
