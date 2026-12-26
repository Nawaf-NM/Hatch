"""يربط الواجهة والأيقونة والاختصارات بالـ Controller.

الواجهة (view) منفصلة: web.WebView في البرنامج، وواجهة وهمية في الاختبارات.
كل الأحداث من أي خيط تمر عبر طابور واحد يقرأه خيط التطبيق فقط (pump)."""
import collections
import copy
import datetime
import heapq
import itertools
import json
import os
import queue
import sys
import threading
import time
from concurrent.futures import Future

import autostart
import i18n
import memtrim
import sound
import camhub
import camlight
from camhub import CameraHub
import forms
from alert import OpenAlert
from core import (NAMES, PARTIAL, SOURCES, CommandRejected, Controller, clock_text,
                  manual_seconds, partial_seconds)
from hotkeys import HotkeyManager
from oplog import OpLog
from settings import FORBIDDEN, SERVICE, Settings

DEFAULT_MOVING_SECONDS = 15
SNAP_AFTER_CMD = 2.0             # لقطة السجل بعد الأمر بثانيتين (الباب بدأ يتحرك)
SNAP_AFTER_SENSOR = 1.0          # وبعد ما يتغير الحساس بثانية
CLIP_SECONDS = 10                # فيديو قصير لما ينفتح الباب من برا البرنامج
OWN_OPEN_WINDOW = 90             # فتح خلال هالمدة بعد أمر فتح من البرنامج = من البرنامج
OPENING = ("open", "quarter", "half", "partial")


def state_path():
    """آخر حالة معروفة للباب (لملخص التشغيل): %APPDATA%\\Hatch\\state.json."""
    from settings import app_dir
    return os.path.join(app_dir(), "state.json")


def load_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(data):
    try:
        tmp = state_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, state_path())
    except OSError:
        pass


def when_text(t, now=None):
    """«اليوم 5:41 م» / «أمس 11:20 م» / «2026-12-19 8:05 ص»."""
    day = datetime.date.fromtimestamp(t)
    today = datetime.date.fromtimestamp(now or time.time())
    if day == today:
        label = "اليوم"
    elif day == today - datetime.timedelta(days=1):
        label = "أمس"
    else:
        label = day.isoformat()
    return f"{label} {clock_text(t)}"
TRIM_EVERY = 300                 # والنافذة مخفية: تخفيف الذاكرة كل 5 دقائق
CALIBRATION_RANGE = (3, 120)     # ثواني مقبولة للفتح الكامل
PRESETS = {25: "quarter", 50: "half", 75: "partial"}
MODES = ("mini", "main", "wide", "grid")
MODE_NAMES = {"mini": "مصغّر", "main": "طولي", "wide": "عريض", "grid": "الكاميرات"}
DEFAULT_SIZES = {"mini": (360, 330), "main": (420, 760), "wide": (820, 520), "grid": (1310, 744)}
GRID_MIN = (700, 450)    # أصغر من كذا: وضع الكاميرات ما يناسب، ويرجع التبديل التلقائي
FRAME = (16, 40)   # فرق تقريبي بين حجم النافذة الخارجي ومساحة الصفحة في ويندوز


def pick_layout(w, h, current=None):
    """أي شكل يناسب مساحة الصفحة. نفس القاعدة في webui/app.js.
    وضع الكاميرات ما يتختار تلقائياً، بس يبقى إذا النافذة تكفيه."""
    if current == "grid" and w >= GRID_MIN[0] and h >= GRID_MIN[1]:
        return "grid"
    if w >= 700 and h >= 400 and w > h * 1.15:
        return "wide"
    if w >= 380 and h >= 560:
        return "main"
    return "mini"
BACKUP_APP = "hatch-backup"
OLD_BACKUP_APPS = {"garage-backup"}   # نسخ قبل الاسم الجديد
LEGACY_CAMERA_KEYS = {"camera_enabled", "camera_host", "camera_port", "camera_quality"}
STATE_TEXT = {"offline": "غير متصل", "ready": "متصل", "moving": "جاري الإرسال...", "error": "خطأ"}
SHORT = {"open": "فتح", "close": "قفل", "stop": "إيقاف", "quarter": "فتح ربع",
         "half": "فتح نصف", "partial": "فتح 75%"}


def resource(name):
    """مسار ملف مرفق: من التحديث الخفيف إن وُجد، وإلا من hatch.exe."""
    import updater
    return updater.resource(name)


class App:
    def __init__(self, backend=None, settings=None, keyring_module=None,
                 start_hidden=False, use_tray=True, use_hotkeys=True, server=None,
                 clock=time.time, view=None, camera_factory=None, light_factory=None):
        if keyring_module is None:
            import keyring as keyring_module
        self.keyring = keyring_module
        self.settings = settings or Settings()
        i18n.use(resource)
        i18n.set_language(self.settings["language"])
        if self.settings["view_mode"] not in MODES:
            self.settings["view_mode"] = "main"
        self.controller = Controller(backend, min_interval=self.settings["min_interval"],
                                     moving_seconds=self.moving_seconds())
        self.events = queue.Queue()
        self.timers = []
        self._seq = itertools.count()
        self.closing = False
        self.dirty = True
        self.calibration = None       # {"start": وقت نبضة الفتح أو None}
        self.calib_panel = None       # {"phase": idle|sending|running, "note": ...}
        self.alert_info = None        # {"minutes", "sensor"} إذا التنبيه ظاهر
        self.pending_login = None     # أمر ينتظر إدخال الإيميل وكلمة المرور
        self.conn, self.status = "offline", "غير متصل"
        self.door = (None, None)
        self.geom = [None, None, None, None]   # حجم ومكان النافذة الآن
        self.recent = collections.deque(maxlen=5)
        self.box_text = self.saved_seconds()
        self.log = OpLog()
        self.expect = None            # تأكيد الحركة: (رقم، الأمر، الحالة المنتظرة، المهلة)
        self._own_open_at = None      # وقت آخر أمر فتح من البرنامج (monotonic)
        self.toast_info = None        # نافذة الإشعار الصغيرة بالأزرار
        self._toast_no = 0
        self.summary_done = False
        self._expect_no = 0
        self.controller.on_result(self._log_result)
        self.controller.on_result(self._remember_result)
        self.clock = clock
        self.alert = OpenAlert(self.settings["alert_minutes"])
        self.server = server
        if start_hidden and "--hidden" in sys.argv and not self.settings["start_minimized"]:
            start_hidden = False      # من تشغيل الويندوز: النافذة تنفتح إلا لو اختار يبدأ مصغّر
        self.visible = not start_hidden
        import settings as settings_module
        settings_module.migrate_keyring(self.keyring, self.settings["cameras"])
        self.cams = CameraHub(self.settings, self.keyring, SERVICE, post=self.events.put,
                              after=self.after, log=self.log, clock=clock,
                              factory=camera_factory)
        self.cams.on_record = self._camera_recorded
        self.lights = camlight.Lights(self.post, self.log, factory=light_factory)
        self.lights.on_change = self.refresh
        self.cams.light_info = self.lights.info
        self.lights.configure(self.cams.light_cams())

        if view is None:
            from web import WebView
            view = WebView(resource)
        self.view = view
        self.geom = list(self.place(self.settings["view_mode"]))
        self.view.attach(self, hidden=start_hidden)
        self.controller.on_state(lambda s, m: self.events.put(("state", s, m)))
        self.controller.on_door(lambda o, t, first: self.events.put(("door", o, t, first)))

        self.tray = None
        if use_tray:
            try:
                from tray import Tray
                self.tray = Tray(on_command=lambda c: self.dispatch(c, "tray"),
                                 on_show=lambda: self.events.put(("show",)),
                                 on_exit=lambda: self.events.put(("exit",)),
                                 on_mode=lambda m: self.events.put(("mode", m)),
                                 on_away=lambda: self.post(lambda: self.set_away(not self.settings["away_mode"])),
                                 away=lambda: self.settings["away_mode"])
                self.tray.notifications = self.settings["notifications"]
                self.tray.start()
            except Exception:
                self.tray = None    # بدون أيقونة: إغلاق النافذة يقفل البرنامج

        self.hotkeys = HotkeyManager(lambda c: self.dispatch(c, "hotkey")) if use_hotkeys else None
        problems = self.register_hotkeys()
        if self.settings["autostart"]:
            try:
                autostart.set_enabled(True)     # يحدّث المسار لو انتقل الملف
            except Exception:
                pass
        if problems and sys.platform == "win32":
            self.notify("الاختصارات", "\n".join(problems))

        self.after(1, self._alert_loop)
        self.after(20, self._trim_loop)
        self.preconnect()
        self.apply_camera()
        if self.server:
            self.server.handler = self.handle_ipc

    # ---------- أدوات ----------
    def moving_seconds(self):
        return self.settings["full_open_seconds"] or DEFAULT_MOVING_SECONDS

    def saved_seconds(self):
        return self.keyring.get_password(SERVICE, "seconds") or "3"

    def saved_login(self):
        saved = self.keyring.get_password(SERVICE, "login")
        return json.loads(saved) if saved else None

    def notify(self, title, message):
        if self.tray:
            self.tray.notify(title, message)

    def set_status(self, text):
        self.status = text
        self.refresh()

    def refresh(self):
        self.dirty = True

    # ---------- الطابور والمؤقتات ----------
    def dispatch(self, cmd, source):
        """آمن من أي خيط. يرجع Future بـ (ok, message)؛ ok=None يعني أُلغي."""
        done = Future()
        self.events.put(("cmd", cmd, source, done))
        return done

    def call(self, fn, *args, timeout=10):
        """ينفذ fn في خيط التطبيق وينتظر النتيجة (للواجهة: get/save settings)."""
        done = Future()
        self.events.put(("call", fn, args, done))
        return done.result(timeout)

    def post(self, fn, *args):
        """مثل call بدون انتظار."""
        self.events.put(("call", fn, args, None))

    def after(self, seconds, fn):
        heapq.heappush(self.timers, (time.monotonic() + seconds, next(self._seq), fn))

    def pump(self, wait=0.0):
        """ينفذ الأحداث المنتظرة والمؤقتات المستحقة، ثم يحدّث الواجهة مرة وحدة."""
        try:
            event = self.events.get(timeout=wait) if wait else self.events.get_nowait()
            while True:
                self._safe(self._handle, event)
                event = self.events.get_nowait()
        except queue.Empty:
            pass
        now = time.monotonic()
        while self.timers and self.timers[0][0] <= now and not self.closing:
            _, _, fn = heapq.heappop(self.timers)
            self._safe(fn)
        if self.dirty and not self.closing:
            self.dirty = False
            self.view.render(self.snapshot())

    def _safe(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:     # لا نسمح لخطأ واحد يوقف الطابور
            self.set_status(f"خطأ داخلي: {e}")

    def loop_forever(self):
        while not self.closing:
            wait = 0.05
            if self.timers:
                wait = min(wait, max(0.001, self.timers[0][0] - time.monotonic()))
            self.pump(wait)

    def _handle(self, event):
        kind = event[0]
        if kind == "cmd":
            self._execute(*event[1:])
        elif kind == "sent":
            self._finished(*event[1:])
        elif kind == "state":
            self.conn, self.status = event[1], event[2]
            if self.tray:
                self.tray.set_state(event[1], event[2])
            self.refresh()
        elif kind == "door":
            self._door_changed(*event[1:])
        elif kind == "show":
            self.show()
        elif kind == "exit":
            self.exit()
        elif kind == "mode":
            self.set_mode(event[1])
        elif kind == "camera":
            self.camera_changed(event[1])
        elif kind == "call":
            fn, args, done = event[1:]
            try:
                result = fn(*args)
            except Exception as e:
                if done is None:
                    raise
                done.set_exception(e)
            else:
                if done is not None:
                    done.set_result(result)

    # ---------- ما تعرضه الواجهة ----------
    def custom_seconds(self):
        return {"quarter": self.settings["quarter_seconds"], "half": self.settings["half_seconds"]}

    def presets(self):
        """ثواني كل زر جزئي، أو None إذا ما تنعرف (لا إعدادات ولا معايرة)."""
        full = self.settings["full_open_seconds"]
        custom = self.custom_seconds()
        out = {}
        for p, cmd in PRESETS.items():
            out[cmd] = custom.get(cmd) or (round(full * p / 100, 1) if full else None)
        return out

    def snapshot(self):
        is_open, changed_at = self.door
        # الشارة تبين الاتصال: «جاري الإرسال» بس قبل ما ترد القطعة، وبعدها «متصل»
        ui_conn = self.conn
        if ui_conn == "moving":
            ui_conn = "moving" if self.controller.sending else "ready"
        hk = self.settings["hotkeys"] if self.settings["hotkeys_enabled"] else {}
        last = self.recent[0] if self.recent else None
        return {
            "conn": ui_conn,
            "conn_text": STATE_TEXT.get(ui_conn, ui_conn),
            "moving": self.conn == "moving",
            "status": self.status,
            "door": is_open,
            "door_since": clock_text(changed_at) if changed_at else "",
            "door_minutes": int((self.clock() - changed_at) // 60) if changed_at else None,
            "alert_minutes": self.settings["alert_minutes"],
            "full": self.settings["full_open_seconds"],
            "presets": self.presets(),
            "box": self.box_text,
            "hotkeys": {k: v for k, v in hk.items() if v},
            "recent": list(self.recent),
            "last": f"{last['text']} · {last['time']}" if last else "",
            "mode": self.settings["view_mode"],
            "auto_layout": bool(self.settings["auto_layout"]),
            "ui_scale": self.settings["ui_scale"],
            "theme": self.settings["theme"],
            "lang": i18n.language(),
            "modes": MODE_NAMES,
            "calibration": self.calibration_state(),
            "alert": self.alert_info,
            "away": bool(self.settings["away_mode"]),
            "login": self.pending_login is not None,
            "logged_in": self.keyring.get_password(SERVICE, "login") is not None,
            **dict(zip(("camera", "cameras"), self.cams.snapshot())),
        }

    def calibration_state(self):
        if not self.calib_panel:
            return None
        full = self.settings["full_open_seconds"]
        state = dict(self.calib_panel, steps=forms.CALIBRATION_STEPS,
                     current=f"الحالي: {full:g} ث" if full else "لم تُعاير بعد")
        if self.calibration and self.calibration["start"] is not None:
            state["phase"] = "running"
            state["elapsed"] = round(time.time() - self.calibration["start"], 1)
        return state

    # ---------- السجل: لقطة الكاميرا وتأكيد الحركة ----------
    def _snap_name(self):
        """اسم لقطة جديدة إذا الخيار شغال وفيه كاميرا، وإلا None."""
        if not self.settings["door_snapshots"]:
            return None
        try:
            return camhub.snap_name() if self.cams.can_snap() else None
        except Exception:
            return None

    def _log_result(self, cmd, source, status, message, seconds=None):
        """من خيط الاتصال: يسجل نتيجة الأمر (ومعها لقطة)، والباقي في خيط التطبيق."""
        door_cmd = cmd in NAMES and status in ("ok", "failed")
        img = self._snap_name() if door_cmd else None
        self.log.on_result(cmd, source, status, message, seconds, img=img)
        if door_cmd:
            self.events.put(("call", self._after_result, (cmd, status, img), None))

    def _after_result(self, cmd, status, img):
        if cmd in OPENING:
            self._own_open_at = time.monotonic()
        if img:
            self.after(SNAP_AFTER_CMD, lambda: self.cams.capture(img))   # الباب بدأ يتحرك
        if status == "ok":
            self._expect_move(cmd)

    def move_wait(self):
        """كم ننتظر الحساس بعد الأمر (داخل القراءة السريعة بعد الأوامر)."""
        return min(max(self.moving_seconds() + 10, 20), 55)

    def _expect_move(self, cmd):
        """بعد أمر وصل: ننتظر الحساس يبين إن الباب تحرك. ما نعيد الإرسال أبداً."""
        self.expect = None
        if not self.settings["verify_move"] or cmd == "stop":
            return
        want = cmd != "close"                  # فتح وربع ونصف: لازم ينفتح. قفل: لازم ينقفل
        now = self.door[0]
        if now is None or now == want:         # بدون حساس، أو الباب أصلاً على الحالة المطلوبة
            return
        self._expect_no += 1
        no, wait = self._expect_no, self.move_wait()
        self.expect = (no, cmd, want, wait)
        self.after(wait, lambda: self._check_moved(no))

    def _check_moved(self, no):
        if not self.expect or self.expect[0] != no:
            return                             # تحرك، أو جا أمر أحدث
        _, cmd, want, wait = self.expect
        self.expect = None
        text = f"أمر {NAMES.get(cmd, cmd)} وصل للقطعة لكن الحساس ما شاف حركة خلال {wait:g} ث. راقب الباب."
        self.log.write("تأكيد الحركة", "sensor", "failed", text, img=self._capture_now())
        if self.settings["door_sound"]:
            sound.play("warn")
        self.notify("الباب ما تحرك", text)
        if self.visible:
            self.view.message("error", "الباب ما تحرك", text)
        else:
            self.show_toast("nomove", "الباب ما تحرك", text, None,
                            [["open", "افتح البرنامج"], ["ok", "تمام"]])

    def _capture_now(self, delay=0):
        img = self._snap_name()
        if img:
            if delay:
                self.after(delay, lambda: self.cams.capture(img))
            else:
                self.cams.capture(img)
        return img

    def _remember_result(self, cmd, source, status, message, seconds=None):
        """من خيط الاتصال: آخر العمليات للوضع العريض."""
        if status not in ("ok", "failed"):
            return
        text = f"{SHORT.get(cmd, cmd)} · من {SOURCES.get(source, source)}"
        if status == "failed":
            text += " · فشل"
        self.events.put(("call", self._add_recent,
                         ({"text": text, "time": clock_text(), "ok": status == "ok"},), None))

    def _add_recent(self, item):
        self.recent.appendleft(item)
        self.refresh()

    # ---------- الأوامر ----------
    def seconds_for(self, cmd):
        def from_box():
            seconds = manual_seconds(self.box_text)
            self.keyring.set_password(SERVICE, "seconds", f"{seconds:g}")
            return seconds
        return partial_seconds(cmd, self.settings["full_open_seconds"], from_box,
                               self.custom_seconds())

    def set_box(self, text):
        self.box_text = str(text).strip()

    def _execute(self, cmd, source, done, seconds=None):
        if self.calibration and source != "calibration":
            self.cancel_calibration("أُلغيت المعايرة بسبب أمر جديد")
        try:
            if seconds is None:
                seconds = self.seconds_for(cmd)
        except ValueError as e:
            self._fail_early(cmd, source, done, str(e))
            return
        login = self.saved_login()
        if login:
            self.log.add_secrets(login.get("email"), login.get("password"))
            self._send(cmd, source, done, seconds, login)
            return
        if source == "cli":
            # سطر الأوامر ما ينتظر إدخال: نفتح النافذة ونرفض الأمر
            self.show()
            self._fail_early(cmd, source, done, "سجّل الدخول من النافذة أول مرة")
            return
        if self.pending_login:                   # طلب أقدم ينتظر: الجديد يحل محله
            old = self.pending_login
            self.pending_login = None
            old[2].set_result((None, "أُلغي بأمر أحدث"))
        self.pending_login = (cmd, source, done, seconds)
        self.show()
        self.refresh()

    def submit_login(self, email, password):
        """من نافذة الدخول في الواجهة. لا يُكتب الإيميل أو كلمة المرور في أي ملف."""
        pending, self.pending_login = self.pending_login, None
        self.refresh()
        email, password = str(email or "").strip(), str(password or "")
        if not pending:
            return
        cmd, source, done, seconds = pending
        if not email or not password:
            self._fail_early(cmd, source, done, "لم يُسجَّل الدخول")
            return
        self.log.add_secrets(email, password)
        self._send(cmd, source, done, seconds, {"email": email, "password": password})

    def cancel_login(self):
        self.submit_login("", "")

    def _send(self, cmd, source, done, seconds, login):
        future = self.controller.send(cmd, source, login, seconds)
        future.add_done_callback(
            lambda f: self.events.put(("sent", cmd, source, login, f, done)))

    def _fail_early(self, cmd, source, done, message):
        self.log.write(cmd, source, "rejected", message)
        self.set_status(message)
        if source == "ui":
            self.view.message("error", "ما انرسل", message)
        else:
            self.notify(f"ما انرسل: {NAMES.get(cmd, cmd)}", message)
        done.set_result((False, message))

    def _finished(self, cmd, source, login, future, done):
        name = NAMES.get(cmd, cmd)
        if future.cancelled():
            done.set_result((None, "أُلغي بأمر أحدث"))
            return
        error = future.exception()
        if error is None:
            self.keyring.set_password(SERVICE, "login", json.dumps(login))
            message = "انرسل الفتح ثم الإيقاف" if cmd in PARTIAL else f"انرسل أمر {name}"
            self.notify("Hatch", f"{message} ({SOURCES.get(source, source)})")
            self.refresh()
            done.set_result((True, message))
        elif isinstance(error, CommandRejected):
            self.set_status(str(error))
            done.set_result((False, str(error)))
        else:
            text = f"{type(error).__name__}: {error}"
            for secret in self.log.secrets:
                text = text.replace(secret, "***")
            if cmd in PARTIAL:
                text += "\nراقب الباب"
            self.notify(f"فشل {name}", text)
            if source == "ui":
                self.view.message("error", f"فشل {name}", text)
            done.set_result((False, text))

    def preconnect(self):
        login = self.saved_login()
        if login:
            self.controller.connect(login)

    def forget(self):
        if self.keyring.get_password(SERVICE, "login"):
            self.keyring.delete_password(SERVICE, "login")
        self.controller.disconnect("انمسحت بيانات الدخول")
        self.refresh()

    # ---------- الإعدادات ----------
    def register_hotkeys(self):
        if not self.hotkeys:
            return []
        if not self.settings["hotkeys_enabled"]:
            self.hotkeys.stop()
            return []
        return self.hotkeys.start(self.settings["hotkeys"])

    def apply_settings(self):
        i18n.set_language(self.settings["language"])
        if hasattr(self.view, "set_language"):
            self.view.set_language()
        if self.tray and hasattr(self.tray, "relabel"):
            self.tray.relabel()
        self.apply_camera()
        self.controller.min_interval = self.settings["min_interval"]
        self.controller.moving_seconds = self.moving_seconds()
        self.alert.set_minutes(self.settings["alert_minutes"])
        if self.tray:
            self.tray.notifications = self.settings["notifications"]
        errors = self.register_hotkeys()
        if sys.platform == "win32":
            try:
                autostart.set_enabled(self.settings["autostart"])
            except OSError as e:
                errors.append(f"التشغيل مع الويندوز: {e}")
        else:
            errors = [e for e in errors if "ويندوز فقط" not in e]
        self.settings.save()
        self.refresh()
        return errors

    # ---------- النسخة الاحتياطية ----------
    def export_backup(self):
        """كل الإعدادات بدون بيانات الدخول (هذي في keyring بس وما تطلع من الجهاز)."""
        keep = {k: copy.deepcopy(v) for k, v in self.settings.data.items()
                if k not in FORBIDDEN and k not in LEGACY_CAMERA_KEYS}
        import updater
        return {"app": BACKUP_APP, "version": 1, "build": updater.BUILD,
                "saved_at": datetime.datetime.now().isoformat(timespec="seconds"), "settings": keep}

    def import_backup(self, data):
        bad = {"ok": False, "error": "الملف هذا مو نسخة احتياطية من Hatch"}
        if not isinstance(data, dict) or data.get("app") not in {BACKUP_APP, *OLD_BACKUP_APPS} \
                or not isinstance(data.get("settings"), dict):
            return bad
        saved = data["settings"]
        merged = copy.deepcopy(self.settings.data)
        for k, v in saved.items():
            if k in FORBIDDEN or k not in merged or k in LEGACY_CAMERA_KEYS:
                continue
            if k == "hotkeys":
                if isinstance(v, dict):
                    merged["hotkeys"].update({c: str(t) for c, t in v.items() if c in merged["hotkeys"]})
            else:
                merged[k] = v
        try:                                  # نفس فحص نافذة الإعدادات
            changes = forms.validate_settings(forms.settings_form(merged))
        except Exception as e:
            return {"ok": False, "error": f"الملف فيه قيم غير صحيحة: {e}"}
        for k, v in changes.items():
            self.settings[k] = v
        cams = saved.get("cameras")
        if isinstance(cams, list):
            entries, seen = [], set()
            for i, e in enumerate(cams):
                if isinstance(e, dict):
                    e = camhub.clean_entry(e, i + 1)
                    if e["id"] not in seen:
                        seen.add(e["id"])
                        entries.append(e)
            self.settings["cameras"] = entries[:camhub.MAX_CAMERAS]
            sel = saved.get("camera_selected")
            self.settings["camera_selected"] = sel if sel in seen else None
        if isinstance(saved.get("window_places"), dict):
            self.settings["window_places"] = {m: p for m, p in saved["window_places"].items()
                                              if m in MODES and isinstance(p, list)}
        warnings = self.apply_settings()
        mode = saved.get("view_mode")
        self.set_mode(mode if mode in MODES else self.settings["view_mode"])
        return {"ok": True, "warnings": warnings,
                "text": "انسترجعت الإعدادات. إذا تطلب الكاميرات أو Meross كلمة مرور، أدخلها مرة وحدة."}

    def get_settings(self):
        form = forms.settings_form(self.settings)
        form["cameras"] = forms.cameras_form(self.cams.entries(), self.cams.login, self.cams.light_login)
        return form

    def save_settings(self, form):
        """يرجع {"ok": bool, "error": نص, "warnings": [..]}."""
        try:
            changes = forms.validate_settings(form)
            cams = None
            if "cameras" in form:
                cams = forms.validate_cameras(form["cameras"], self.cams.entries(), self.cams.login,
                                              self.cams.light_login)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        for k, v in changes.items():
            self.settings[k] = v
        if cams is not None:
            entries, logins, removed, light_logins = cams
            self.settings["cameras"] = entries
            for cid, (user, password) in logins.items():
                self.cams.store_login(cid, user, password)
            for cid, password in light_logins.items():
                self.cams.store_light_login(cid, password)
            for cid in removed:
                self.cams.forget_login(cid)
        return {"ok": True, "warnings": self.apply_settings()}

    # ---------- الكاميرات ----------
    @property
    def camera(self):
        """الكاميرا المختارة (أو None)."""
        return self.cams.current()

    def apply_camera(self):
        """إعدادات جديدة (أو أول تشغيل): كل كاميرا تغيرت تتصل من جديد، وبثها يشتغل."""
        self.lights.configure(self.cams.light_cams())
        self.cams.sync(self.visible)
        self.auto_live()
        self.refresh()

    def auto_live(self, fresh=False):
        self.cams.auto_live(self.visible, self.settings["view_mode"], fresh)

    def camera_changed(self, cid):
        self.cams.changed(cid)
        self.refresh()

    def camera_action(self, action, cid=None):
        """من الصفحة: live / still / refresh / login / select / light."""
        if action == "light":
            self.lights.toggle(cid if cid else self.cams.selected)
            self.refresh()
            return
        self.cams.action(action, self.visible, cid)
        if action == "select":
            self.auto_live()
        self.refresh()

    # ---------- تسجيل الكاميرا ----------
    def _camera_recorded(self, event, name, path, error):
        if event == "started":
            self.notify("تسجيل الكاميرا", f"بدأ تسجيل {name}")
        elif event == "saved":
            text = f"{name}\nالملف: {os.path.basename(path)}\nالمجلد: {os.path.dirname(path)}"
            if error:
                text += f"\n({error})"
            self.notify("انحفظ التسجيل", f"{name}: {os.path.basename(path)}")
            if self.visible:
                self.view.message("info", "انحفظ التسجيل", text)
        else:
            self.notify("التسجيل", error or "ما انحفظ التسجيل")
            if self.visible:
                self.view.message("error", "التسجيل", error or "ما انحفظ التسجيل")
        self.refresh()

    def open_clip(self, name):
        """من نافذة السجل: يشغّل فيديو من مجلد التسجيلات (اسم ملف بس، بدون مسارات)."""
        if not isinstance(name, str) or os.path.basename(name) != name or not name.lower().endswith(".mp4"):
            return False
        path = os.path.join(camhub.record_dir(), name)
        if not os.path.isfile(path):
            self.view.message("error", "التسجيلات", "الفيديو مو موجود (انحذف أو انتقل)")
            return False
        try:
            if sys.platform == "win32":
                os.startfile(path)
            return True
        except OSError as e:
            self.view.message("error", "التسجيلات", f"ما قدرت أشغّل الفيديو: {e}")
            return False

    def light_diagnose(self, cid):
        """زر «فحص النور» في الإعدادات: يجرب طرق النور ويفتح ملف النتيجة."""
        cam = next((c for c in self.cams.light_cams() if c[0] == str(cid)), None)
        if not cam:
            self.view.message("error", "فحص النور", "فعّل «الكاميرا فيها كشاف» واكتب كلمة المرور واحفظ أول")
            return
        if getattr(self, "_diag_running", False):
            return
        self._diag_running = True
        if self.visible:                       # البث المباشر للكاميرا عشان تشوف النور
            self.cams.action("select", self.visible, cam[0])
            self.cams.action("live", self.visible, cam[0])
            self.refresh()
        from settings import app_dir
        path = os.path.join(app_dir(), "light-check.txt")
        self.view.message("info", "فحص النور",
                          "راقب الكاميرا: بيجرب 4 طرق، كل وحدة 8 ثواني. بعدها ينفتح ملف فيه النتيجة.")

        def work():
            try:
                camlight.diagnose(cam[1], cam[2], path)
            finally:
                self.post(self._diag_done, path)
        threading.Thread(target=work, daemon=True).start()

    def _diag_done(self, path):
        self._diag_running = False
        self.log.write("فحص النور", "camera", "info", "انكتبت النتيجة في light-check.txt")
        try:
            if sys.platform == "win32":
                os.startfile(path)
        except OSError:
            pass

    def open_recordings(self):
        folder = camhub.record_dir()
        try:
            os.makedirs(folder, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)
        except OSError as e:
            self.view.message("error", "التسجيلات", f"ما قدرت أفتح المجلد: {e}")

    def submit_camera_login(self, user, password):
        self.cams.submit_login(user, password, self.visible)
        self.auto_live()
        self.refresh()

    def cancel_camera_login(self):
        self.cams.cancel_login()
        self.refresh()

    def restart(self):
        """يشغّل نسخة جديدة من البرنامج ويقفل هذي."""
        import os
        import subprocess
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--restart"]
        else:
            import updater
            cmd = [sys.executable, os.path.join(updater.bundle_dir(), "main.py"), "--restart"]
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")   # نسخة مستقلة عن هذي
        flags = 0x00000008 if sys.platform == "win32" else 0        # DETACHED_PROCESS
        try:
            subprocess.Popen(cmd, env=env, creationflags=flags, close_fds=True)
        except OSError as e:
            self.view.message("error", "إعادة التشغيل", f"اقفل البرنامج وشغّله بنفسك: {e}")
            return
        self.exit()

    def open_settings(self):
        """زر «الإعدادات»: نافذة مستقلة (أو تقديمها إذا كانت مفتوحة)."""
        self.view.open_settings()

    def open_log(self):
        """زر «السجل»: نافذة السجل (أو الملف النصي إذا الواجهة ما تدعمها)."""
        if hasattr(self.view, "open_log"):
            self.view.open_log()
        else:
            self.open_log_file()

    def open_log_file(self):
        try:
            self.log.open()
        except OSError as e:
            self.view.message("error", "خطأ", f"ما قدرت أفتح السجل: {e}")

    def log_data(self, version=None):
        """لنافذة السجل: العمليات إذا تغيّرت عن version، مع الثيم واللغة."""
        size, records = self.log.entries()
        out = {"v": size, "theme": self.settings["theme"], "lang": i18n.language()}
        if version != size:
            out["entries"] = records
        return out

    # ---------- وضع العرض ----------
    def fixed_scale(self):
        scale = self.settings["ui_scale"]
        return scale if isinstance(scale, (int, float)) and scale > 0 else 1.0

    def place(self, mode):
        """حجم ومكان الوضع. الحجم المحفوظ يُهمل إذا ما يناسب الوضع (حفظ قديم غلط).
        مع خط ثابت أكبر، الحجم الافتراضي يكبر بنفس النسبة."""
        saved = self.settings["window_places"].get(mode) or []
        z = self.fixed_scale()
        w, h = (round(v * z) for v in DEFAULT_SIZES[mode])
        if len(saved) >= 2 and (not self.settings["auto_layout"] or pick_layout(
                (saved[0] - FRAME[0]) / z, (saved[1] - FRAME[1]) / z, mode) == mode):
            w, h = int(saved[0]), int(saved[1])
        x, y = (int(saved[2]), int(saved[3])) if len(saved) == 4 else (None, None)
        return w, h, x, y

    def set_mode(self, mode):
        """اختيار وضع من الزر أو القائمة: يغيّر الشكل وحجم النافذة."""
        if mode not in MODES:
            return
        self.visible = True                    # تبديل الوضع يظهر النافذة
        changed = mode != self.settings["view_mode"]
        if changed:
            self.cams.hidden()                 # بث الوضع القديم يوقف، وبث الوضع الجديد يشتغل
        self.settings["view_mode"] = mode
        self.settings.save()
        place = self.place(mode)
        self.geom = list(place[:2]) + list(self.geom[2:])
        self.view.apply_mode(mode, *place)
        self.auto_live(fresh=changed)
        self.refresh()

    def layout_changed(self, mode):
        """الصفحة استقرت بعد تغيير الحجم وتقول أي شكل ظاهر.
        مع التبديل التلقائي يصير هذا هو الوضع، والحجم الحالي ينحفظ تحت الشكل الظاهر فعلاً."""
        if mode not in MODES:
            return
        if self.settings["auto_layout"] and mode != self.settings["view_mode"]:
            self.settings["view_mode"] = mode
            self.auto_live()
            self.refresh()
        self._store_place()

    def window_resized(self, w, h):
        self.geom[0:2] = [int(w), int(h)]      # ينحفظ لما تستقر الصفحة (layout_changed)

    def window_moved(self, x, y):
        self.geom[2:4] = [int(x), int(y)]
        saved = self.settings["window_places"].get(self.settings["view_mode"])
        if saved and len(saved) >= 2:          # تحريك فقط: نحدّث المكان ونخلي الحجم
            self.settings["window_places"][self.settings["view_mode"]] = (
                [int(saved[0]), int(saved[1])] + self.geom[2:4])

    def window_moved_px(self, x, y):
        """مكان النافذة ببكسل الشاشة الفعلي: يرجّعها لنفس المكان بالضبط بعد التحديث أو إعادة التشغيل
        (تحويل الأبعاد مع تكبير ويندوز 125%/150% كان يزحزحها)."""
        self.settings["window_px"][self.settings["view_mode"]] = [int(x), int(y)]

    def window_px(self, mode=None):
        p = self.settings["window_px"].get(mode or self.settings["view_mode"])
        return (int(p[0]), int(p[1])) if isinstance(p, list) and len(p) == 2 else None

    def _store_place(self):
        if None in self.geom:
            return
        self.settings["window_places"][self.settings["view_mode"]] = list(self.geom)

    def remember_place(self):
        try:
            self.settings.save()
        except OSError:
            pass

    # ---------- المعايرة ----------
    def preset(self, percent):
        """أزرار الربع والنص و75%: ثواني الإعدادات إن وُجدت، وإلا النسبة من المعايرة."""
        cmd = PRESETS[percent]
        seconds = self.presets()[cmd]
        done = Future()
        if not seconds:
            self._fail_early(cmd, "ui", done, "سوِّ المعايرة أول")
            return done
        self._execute(cmd, "ui", done, seconds)
        return done

    def open_calibration(self):
        if not self.calib_panel:
            self.calib_panel = {"phase": "idle", "note": ""}
        self.show()
        self.refresh()

    def close_calibration(self):
        """زر الإلغاء أو إغلاق نافذة المعايرة: يلغي المعايرة الجارية إن وُجدت."""
        self.cancel_calibration()
        self.calib_panel = None
        self.refresh()

    def start_calibration(self):
        if self.calibration:
            return None
        self.open_calibration()
        self.calibration = {"start": None}
        self.calib_panel = {"phase": "sending", "note": ""}
        done = Future()
        self._execute("open", "calibration", done)
        done.add_done_callback(lambda f: self.post(self._calibration_sent, f.result()))
        return done

    def _calibration_sent(self, result):
        ok, message = result
        if not self.calibration:
            return
        if not ok:
            self.cancel_calibration(f"فشلت المعايرة: {message.splitlines()[0]}")
            return
        last = self.controller.last_command
        self.calibration["start"] = last[1] if last and last[0] == "open" else time.time()
        self._tick()

    def _tick(self):
        if not self.calibration or self.calibration["start"] is None:
            return
        self.refresh()
        self.after(0.1, self._tick)

    def finish_calibration(self):
        if not self.calibration or self.calibration["start"] is None:
            return None
        elapsed = round(time.time() - self.calibration["start"], 1)
        self.calibration = None
        low, high = CALIBRATION_RANGE
        if not low <= elapsed <= high:
            self.log.write("المعايرة", "ui", "rejected", f"{elapsed:g} ث خارج المدى")
            self.calib_panel = {"phase": "idle", "note": f"{elapsed:g} ث غير منطقي، أعد المعايرة"}
            self.refresh()
            return None
        self.settings["full_open_seconds"] = elapsed
        self.log.write("المعايرة", "ui", "ok", f"زمن الفتح الكامل {elapsed:g} ث")
        self.apply_settings()
        self.calib_panel = None                   # انتهت: نطلع من نافذة المعايرة
        self.set_status(f"انحفظت المعايرة: {elapsed:g} ث. الباب الآن مفتوح")
        self.notify("المعايرة", f"انحفظ زمن الفتح الكامل: {elapsed:g} ث")
        return elapsed

    def cancel_calibration(self, message="أُلغيت المعايرة"):
        if not self.calibration:
            return
        self.calibration = None
        self.log.write("المعايرة", "ui", "cancelled", message)
        if self.calib_panel:
            self.calib_panel = {"phase": "idle", "note": message}
        self.refresh()

    # ---------- سطر الأوامر ----------
    def handle_ipc(self, cmd):
        """من خيط الـ socket: أمر من hatch.exe open|close|..."""
        if cmd == "show":
            self.events.put(("show",))
            return True, "فُتحت النافذة"
        try:
            return self.dispatch(cmd, "cli").result(timeout=190)
        except Exception:
            return False, "ما وصلت نتيجة في الوقت، راقب الباب"

    # ---------- تنبيه الفتح الطويل ----------
    def _alert_loop(self):
        try:
            self.check_alert()
        finally:
            self.after(5, self._alert_loop)

    def check_alert(self):
        now = self.clock()
        watched = self.alert.open_at
        event = self.door_event()
        sensor = self.controller.door_open is not None
        if self.alert_info and event and event[1] != watched:
            self.alert_info = None             # تغيّرت الحالة: التنبيه القديم ما عاد صحيح
            self.drop_toast("alert")
            self.refresh()
        if self.alert.update(event, now):
            self.alert.showing = True
            minutes = self.alert.minutes_open(now)
            self.log.write("تنبيه الفتح الطويل", "alert", "info", f"ظهر بعد {minutes} دقيقة")
            self.notify("الباب مفتوح من فترة",
                        f"الباب مفتوح من {minutes} دقيقة" if sensor else
                        f"آخر أمر كان فتح قبل {minutes} دقيقة ولم يُرسل قفل")
            self.alert_info = {"minutes": minutes, "sensor": sensor}
            text = (f"الباب مفتوح من {minutes} دقيقة" if sensor else
                    f"آخر أمر كان فتح قبل {minutes} دقيقة ولم يُرسل قفل")
            if not self.show_toast("alert", "الباب مفتوح من فترة", text, self._capture_now(),
                                   [["close", "اقفل الآن"], ["snooze", "بعد 5 دقائق"], ["ignore", "تجاهل"]]):
                self.view.show(attention=True)
            self.refresh()
        if self.alert_info and not self.alert.door_open():
            self.alert_info = None             # انقفل من مكان آخر
            self.drop_toast("alert")
            self.refresh()
        if self.door[0]:
            self.refresh()                     # «منذ X دقائق» تتحدث

    def door_event(self):
        """ما يراقبه التنبيه: الحساس إن كان يقرأ، وإلا آخر أمر أُرسل."""
        c = self.controller
        if c.door_open is not None:
            return ("open" if c.door_open else "closed", c.door_changed_at)
        return c.last_command

    def _door_changed(self, is_open, changed_at, first):
        self.door = (is_open, changed_at)
        self.refresh()
        if self.tray:
            self.tray.set_door(is_open)
        if is_open is None:
            return
        text = "مفتوح" if is_open else "مغلق"
        if self.expect and is_open == self.expect[2]:
            self.expect = None                 # تحرك مثل ما انطلب
        if not first and self.toast_info and self.toast_info["kind"] == "nomove":
            self.drop_toast("nomove")          # تنبيه «ما تحرك» صار قديم: الحساس شاف حركة
            self.log.write("تأكيد الحركة", "sensor", "info", "الحساس شاف الحركة بعد التنبيه")
        img = None if first else self._capture_now(SNAP_AFTER_SENSOR)
        self.log.write("حساس الباب", "sensor", "info", text, img=img)
        if first:
            self.startup_summary(is_open)      # قبل ما نحفظ الحالة الجديدة
        save_state({"t": time.time(), "door": is_open})
        outside = not first and is_open and self.opened_outside()
        if outside and self.settings["clip_on_outside_open"]:
            self.cams.clip(CLIP_SECONDS)
        if not first and (self.settings["door_light"] or not is_open):
            self.lights.door(is_open, is_open and self.night())
        if outside and self.settings["away_mode"]:
            self.away_alarm(img)
        elif not first and is_open and self.settings["door_sound"]:
            sound.play("open")
        if not first:
            self.notify("Hatch", "الباب انفتح" if is_open else "الباب انقفل")
            if self.visible:
                self.after(2, self.cams.door_moved)    # صورة جديدة للباب بعد ما تحرك
        self.check_alert()

    def night(self):
        return camlight.is_night(lat=self.settings["night_lat"], lon=self.settings["night_lon"])

    def opened_outside(self):
        """الباب انفتح وما فيه أمر فتح من البرنامج قريب (ريموت، زر الجدار، تطبيق Meross)."""
        own = self._own_open_at
        return own is None or time.monotonic() - own > OWN_OPEN_WINDOW

    # ---------- وضع الغياب ----------
    def set_away(self, on):
        on = bool(on)
        if self.settings["away_mode"] == on:
            return
        self.settings["away_mode"] = on
        self.settings.save()
        self.log.write("وضع الغياب", "ui", "info", "تشغيل" if on else "إيقاف")
        self.notify("وضع الغياب", "شغال: أي فتح للباب من برا البرنامج ينبهك" if on else "انطفى")
        if self.tray and hasattr(self.tray, "relabel"):
            self.tray.relabel()
        self.refresh()

    def away_alarm(self, img=None):
        text = "وضع الغياب شغال، والباب انفتح من برا البرنامج."
        self.log.write("تنبيه الغياب", "alert", "info", text, img=img)
        if self.settings["door_sound"]:
            sound.play("alarm")
        self.notify("الباب انفتح!", text)
        self.show_toast("away", "الباب انفتح!", text, img,
                        [["close", "اقفل الآن"], ["open", "افتح البرنامج"], ["ok", "تمام"]], force=True)

    # ---------- ملخص التشغيل ----------
    def startup_summary(self, is_open, last=None):
        """أول قراءة للحساس: وش تغيّر من آخر مرة اشتغل فيها البرنامج."""
        if self.summary_done:
            return None
        self.summary_done = True
        last = load_state() if last is None else last
        if not isinstance(last.get("t"), (int, float)):
            return None
        word = {True: "مفتوح", False: "مقفل"}
        was = last.get("door")
        text = f"آخر تشغيل: {when_text(last['t'])}"
        changed = was in (True, False) and was != is_open
        if changed:
            text += f"\nالباب تغيّر والبرنامج مقفل: كان {word[was]}، الحين {word[is_open]}"
        else:
            text += f"\nالباب {word[is_open]} مثل ما كان"
        self.log.write("ملخص التشغيل", "alert", "info", text.replace("\n", " · "))
        self.notify("ملخص", text)
        if changed and is_open:
            self.show_toast("summary", "الباب انفتح والبرنامج مقفل", text, None,
                            [["close", "اقفل الآن"], ["ok", "تمام"]])
        return text

    # ---------- نافذة الإشعار الصغيرة (بأزرار) ----------
    def show_toast(self, kind, title, text, img=None, buttons=None, force=False):
        """إشعار بأزرار تحت يمين الشاشة. والنافذة ظاهرة؟ يكفي اللي فيها (إلا force)."""
        if self.visible and not force:
            return False
        self._toast_no += 1
        self.toast_info = {"id": self._toast_no, "kind": kind, "title": title, "text": text,
                           "img": img, "buttons": buttons or [["ok", "تمام"]]}
        if hasattr(self.view, "toast"):
            self.view.toast(self.toast_info)
        else:
            self.visible = True
            self.view.show(attention=True)
        return True

    def toast_data(self):
        return dict(self.toast_info or {}, theme=self.settings["theme"], lang=i18n.language())

    def drop_toast(self, kind=None):
        if self.toast_info and (kind is None or self.toast_info["kind"] == kind):
            self.toast_info = None
            if hasattr(self.view, "close_toast"):
                self.view.close_toast()

    def toast_choice(self, toast_id, choice):
        info = self.toast_info
        if not info or info["id"] != toast_id:
            return
        self.drop_toast()
        if info["kind"] == "alert" and choice in ("close", "snooze", "ignore"):
            self.alert_choice(choice)
        elif choice == "close":
            self.dispatch("close", "alert")
        if choice == "open":
            self.show()

    def alert_choice(self, choice):
        """من نافذة التنبيه: close (قفل الآن) / snooze / ignore. إغلاقها = تأجيل."""
        if not self.alert_info:
            return
        self.alert_info = None
        self.drop_toast("alert")
        self.refresh()
        if choice == "close":
            self.alert.snooze(self.clock())    # لو فشل القفل يرجع التنبيه بعد 5 دقائق
            self.dispatch("close", "alert")
        elif choice == "ignore":
            self.alert.ignore()
            self.log.write("تنبيه الفتح الطويل", "alert", "info", "تجاهل")
        else:
            self.alert.snooze(self.clock())
            self.log.write("تنبيه الفتح الطويل", "alert", "info", "تأجيل 5 دقائق")

    # ---------- النافذة ----------
    def show(self):
        self.visible = True
        self.view.show()
        self.cams.shown()
        self.auto_live(fresh=True)             # البث هو الافتراضي كل ما تظهر النافذة

    def hide(self):
        self.remember_place()
        self.visible = False
        self.cams.hidden()                     # ما يبقى بث والنافذة مخفية
        self.after(4, self._trim_if_hidden)    # بعد ما يوقف البث
        if self.tray:
            self.view.hide()
        else:
            self.exit()

    def _trim_if_hidden(self):
        if not self.visible and not self.closing:
            memtrim.trim()

    def _trim_loop(self):
        """أول مرة بعد التشغيل بـ 20 ثانية، وبعدها كل 5 دقائق والنافذة مخفية."""
        if self.closing:
            return
        if not self.visible or not any(s.live for s in self.cams.services.values()):
            memtrim.trim()
        self.after(TRIM_EVERY, self._trim_loop)

    def exit(self):
        if self.closing:
            return
        if self.door[0] is not None:
            save_state({"t": time.time(), "door": self.door[0]})
        self.drop_toast()
        self.remember_place()
        self.closing = True
        if self.server:
            self.server.close()
        if self.hotkeys:
            self.hotkeys.stop()
        if self.tray:
            self.tray.stop()
        if self.pending_login:
            self.pending_login[2].set_result((False, "البرنامج انقفل"))
            self.pending_login = None
        self.controller.shutdown()
        self.cams.close()
        self.view.destroy()

    def run(self):
        """خيط التطبيق في الخلفية، والنافذة في الخيط الرئيسي (شرط pywebview)."""
        threading.Thread(target=self.loop_forever, daemon=True, name="app").start()
        try:
            self.view.run()
        finally:
            self.exit()
