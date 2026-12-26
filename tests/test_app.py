"""التطبيق كامل بواجهة وهمية (FakeView) وجهاز وهمي وأيقونة وهمية. ما يحتاج شاشة."""
import json
import threading
import time

import pytest

import tray as tray_module
from mock_meross import MemoryKeyring, MockBackend, MockDoor
from settings import SERVICE, Settings

LOGIN = {"email": "x@example.com", "password": "secret-pass"}


class FakeTray:
    instances = []

    def __init__(self, on_command, on_show, on_exit, on_mode=None, on_away=None, away=None):
        self.on_command, self.on_show, self.on_exit, self.on_mode = on_command, on_show, on_exit, on_mode
        self.on_away, self.away = on_away, away
        self.states, self.notes, self.notifications = [], [], True
        FakeTray.instances.append(self)

    def start(self): pass
    def stop(self): pass

    def set_state(self, state, message=""):
        self.states.append(state)

    def set_door(self, is_open):
        self.door = is_open

    def notify(self, title, message):
        if self.notifications:
            self.notes.append((title, message))


class FakeView:
    """تسجل كل ما يطلبه التطبيق من النافذة."""
    def __init__(self):
        self.snap, self.messages, self.modes = None, [], []
        self.visible, self.destroyed, self.renders = True, False, 0

    def attach(self, app, hidden=False):
        self.app, self.visible = app, not hidden

    def render(self, snapshot):
        json.dumps(snapshot)                 # لازم تنرسل للصفحة كـ JSON
        self.snap = snapshot
        self.renders += 1

    def message(self, kind, title, text):
        self.messages.append((kind, title, text))

    def show(self, attention=False):
        self.visible = True

    def hide(self):
        self.visible = False

    def apply_mode(self, mode, w, h, x, y):
        self.modes.append((mode, w, h, x, y))

    def destroy(self):
        self.destroyed = True

    def open_settings(self):
        self.settings_opened = getattr(self, "settings_opened", 0) + 1

    def close_settings(self):
        pass

    def run(self):
        pass


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(tray_module, "Tray", FakeTray)
    import autostart
    monkeypatch.setattr(autostart, "set_enabled", lambda enabled: None)   # لا نلمس الريجستري
    from app import App
    s = Settings()
    s["min_interval"] = 0
    kr = MemoryKeyring({(SERVICE, "login"): json.dumps(LOGIN), (SERVICE, "seconds"): "2"})
    a = App(backend=MockBackend(MockDoor()), settings=s, keyring_module=kr, use_hotkeys=False,
            view=FakeView())
    a.controller.moving_seconds = 0.05
    yield a
    if not a.closing:
        a.exit()


def run_until(app, future, timeout=3):
    end = time.monotonic() + timeout
    while not future.done() and time.monotonic() < end:
        app.pump(0.01)
    return future.result(0)


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.pump(0.01)
    app.pump()


def snap(app):
    app.dirty = True
    app.pump()
    return app.view.snap


def test_preconnect_ready(app):
    pump(app, 0.3)
    assert snap(app)["status"] == "متصل وجاهز" and snap(app)["conn"] == "ready"
    assert app.tray.states[-1] == "ready"


def test_commands_from_all_sources(app):
    door = app.controller.backend.door
    t = app.tray
    # الأيقونة والاختصار يرسلان من خيوط أخرى
    results = []
    th = threading.Thread(target=lambda: results.append(t.on_command("open")))
    th.start(); th.join()
    assert run_until(app, results[0])[0] is True
    assert run_until(app, app.dispatch("close", "hotkey"))[0] is True
    assert door.kinds == ["open", "close"]
    assert any("الأيقونة" in m for _, m in t.notes)
    assert any("اختصار" in m for _, m in t.notes)


def test_quarter_uses_box_then_calibration(app):
    door = app.controller.backend.door
    app.set_box("1")
    t0 = time.monotonic()
    assert run_until(app, app.dispatch("quarter", "tray"))[0] is True
    assert 0.95 < door.calls[1][1] - door.calls[0][1] < 1.5
    assert app.keyring.get_password(SERVICE, "seconds") == "1"
    app.settings["full_open_seconds"] = 2.0
    assert run_until(app, app.dispatch("half", "ui"))[0] is True     # 1.0 ث
    assert door.kinds == ["open", "close", "open", "close"]


def test_half_without_calibration_rejected(app):
    ok, msg = run_until(app, app.dispatch("half", "tray"))
    assert ok is False and "المعايرة" in msg
    assert app.controller.backend.door.kinds == []


def test_bad_seconds_box(app, monkeypatch):
    app.set_box("50")
    ok, msg = run_until(app, app.dispatch("quarter", "hotkey"))
    assert ok is False and "1 إلى 10" in msg


def test_failure_notifies_and_no_retry(app):
    app.controller.backend.door.fail_on = {"open"}
    ok, msg = run_until(app, app.dispatch("open", "tray"))
    pump(app, 0.3)
    assert ok is False and app.controller.backend.door.kinds == ["open"]
    assert app.tray.notes[-1][0] == "فشل الفتح"
    assert app.tray.states[-1] == "error"


def test_close_window_hides_not_exits(app):
    app.hide()
    pump(app, 0.1)
    assert app.view.visible is False and not app.closing
    app.tray.on_show()
    pump(app, 0.2)
    assert app.view.visible is True


def test_notifications_toggle(app):
    app.settings["notifications"] = False
    app.apply_settings()
    n = len(app.tray.notes)
    run_until(app, app.dispatch("open", "ui"))
    assert len(app.tray.notes) == n


def test_forget(app):
    pump(app, 0.2)
    app.forget()
    pump(app, 0.3)
    assert app.keyring.get_password(SERVICE, "login") is None
    assert snap(app)["status"] == "انمسحت بيانات الدخول"
    assert snap(app)["logged_in"] is False


def test_settings_dialog_validation(app):
    app.settings["min_interval"] = 1.0
    form = app.get_settings()
    assert form["hotkeys"]["open"] == "Ctrl+Alt+O" and form["min_interval"] == "1"
    form["hotkeys"]["open"] = "alt+ctrl+p"
    assert app.save_settings(form) == {"ok": True, "warnings": []}
    assert app.settings["hotkeys"]["open"] == "Ctrl+Alt+P"
    assert Settings()["hotkeys"]["open"] == "Ctrl+Alt+P"          # انحفظ
    form["hotkeys"]["close"] = "Ctrl+Alt+P"
    r = app.save_settings(form)
    assert r["ok"] is False and "مكرر" in r["error"]
    form["hotkeys"]["close"] = "Ctrl+Alt+C"
    form["min_interval"] = "0"
    assert "0.3" in app.save_settings(form)["error"]


def test_exit_from_tray(app):
    app.tray.on_exit()
    pump(app, 0.2) if not app.closing else None
    assert app.closing


# ---------------- المرحلة 2: السجل والمعايرة ----------------
def log_lines(app, sensor=False):
    """أسطر السجل؛ أسطر الحساس مستبعدة إلا إذا طُلبت."""
    pump(app, 0.1)
    lines = open(app.log.path, encoding="utf-8-sig").read().splitlines()
    return lines if sensor else [l for l in lines if "| حساس الباب |" not in l]


def test_every_command_logged_with_source(app):
    run_until(app, app.dispatch("open", "tray"))
    run_until(app, app.dispatch("half", "hotkey"))          # مرفوض: غير معايَر
    app.controller.backend.door.fail_on = {"close"}
    run_until(app, app.dispatch("close", "ui"))
    lines = log_lines(app)
    assert [l.split(" | ")[1:4] for l in lines] == [
        ["الفتح", "الأيقونة", "نجح"],
        ["فتح نصف", "اختصار", "لم يُرسل"],
        ["القفل", "الواجهة", "فشل"],
    ]
    assert app.view.messages[-1][0] == "error"      # مثل الأصلية: خطأ الواجهة في نافذة
    assert not any(m for m in app.view.messages if "نصف" in str(m))   # مصدر الاختصار: إشعار فقط
    text = open(app.log.path, encoding="utf-8-sig").read()
    assert LOGIN["password"] not in text and LOGIN["email"] not in text


def test_calibration_flow(app):
    door = app.controller.backend.door
    assert snap(app)["presets"] == {"quarter": None, "half": None, "partial": None}   # النصف معطّل وخانة الثواني ظاهرة
    app.open_calibration()
    assert snap(app)["calibration"]["phase"] == "idle"
    run_until(app, app.start_calibration())
    assert door.kinds == ["open"]
    app.calibration["start"] -= 12.34          # نحاكي مرور 12.3 ثانية
    assert app.finish_calibration() == pytest.approx(12.3, abs=0.15)
    assert app.settings["full_open_seconds"] == pytest.approx(12.3, abs=0.15)
    from settings import Settings
    assert Settings()["full_open_seconds"] == app.settings["full_open_seconds"]   # محفوظ
    s = snap(app)
    assert s["presets"]["half"] == pytest.approx(s["full"] / 2, abs=0.1)   # الأزرار اشتغلت
    assert s["calibration"] is None                           # النافذة انقفلت وحدها
    assert "انحفظت" in s["status"]
    assert door.kinds == ["open"]              # المعايرة ما ترسل قفل
    assert any("المعايرة" in l and "نجح" in l for l in log_lines(app))


def test_presets_compute_seconds(app):
    app.settings["full_open_seconds"] = 4.0
    app.controller.moving_seconds = 0.05
    door = app.controller.backend.door
    ok, _ = run_until(app, app.preset(25))      # 1.0 ث
    assert ok and 0.95 < door.calls[1][1] - door.calls[0][1] < 1.5
    ok, _ = run_until(app, app.preset(75), timeout=6)   # 3.0 ث (أكثر من حد الخانة 10؟ لا، لكن خارج 1-10 مسموح)
    assert ok and 2.9 < door.calls[3][1] - door.calls[2][1] < 3.6
    lines = log_lines(app)
    assert "فتح ربع (1 ث)" in lines[0] and "فتح جزئي (3 ث)" in lines[1]


def test_preset_75_can_exceed_ten_seconds(app):
    app.settings["full_open_seconds"] = 20.0
    f = app.preset(75)
    pump(app, 0.3)
    assert app.controller.backend.door.kinds == ["open"]      # قُبل 15 ث
    run_until(app, app.dispatch("stop", "ui"))                 # الإيقاف يلغيه
    assert f.result(1)[0] is None


def test_command_during_calibration_cancels_it(app):
    run_until(app, app.start_calibration())
    run_until(app, app.dispatch("stop", "tray"))
    assert app.calibration is None
    assert app.settings["full_open_seconds"] is None
    assert "أُلغيت المعايرة" in snap(app)["calibration"]["note"]   # النافذة باقية تعرض السبب


def test_calibration_failure_and_out_of_range(app):
    app.controller.backend.door.fail_on = {"open"}
    run_until(app, app.start_calibration())
    pump(app, 0.1)
    assert app.calibration is None and "فشلت المعايرة" in snap(app)["calibration"]["note"]
    app.controller.backend.door.fail_on = set()
    run_until(app, app.start_calibration())
    assert app.finish_calibration() is None       # أقل من 3 ث
    assert app.settings["full_open_seconds"] is None


def test_open_log_button(app, monkeypatch):
    opened = []
    monkeypatch.setattr(app.log, "open", lambda: opened.append(app.log.path))
    app.open_log()                              # واجهة الاختبار ما فيها نافذة سجل: الملف النصي
    assert opened
    app.view.open_log = lambda: opened.append("window")
    app.open_log()
    assert opened[-1] == "window"


def test_log_data_for_log_window(app):
    app.log.write("open", "ui", "ok")
    first = app.log_data()
    assert first["entries"][-1]["a"] == "open" and first["entries"][-1]["k"] == "cmd"
    assert first["theme"] == app.settings["theme"] and first["lang"] == "ar"
    assert "entries" not in app.log_data(first["v"])        # ما تغيّر شي: بدون العمليات
    app.log.write("close", "hotkey", "failed", "TimeoutError")
    assert app.log_data(first["v"])["entries"][-1]["st"] == "failed"


# ---------------- المرحلة 3: التنبيه والـ IPC ----------------
def no_sensor(app):
    """القطعة ما أرسلت قراءة: التنبيه يرجع لآخر أمر."""
    app.controller.backend.door.is_open = None
    app.controller.door_open = None


def test_long_open_alert_flow(app):
    no_sensor(app)
    clock = [time.time()]
    app.clock = lambda: clock[0]
    app.settings["alert_minutes"] = 10
    app.apply_settings()
    run_until(app, app.dispatch("open", "ui"))
    app.check_alert()
    assert app.alert_info is None
    app.hide()
    clock[0] += 601
    app.check_alert()
    assert snap(app)["alert"] == {"minutes": 10, "sensor": False}
    assert app.view.visible                                   # النافذة طلعت للتنبيه
    assert any("مفتوح" in t for t, _ in app.tray.notes)
    app.alert_choice("snooze")                                # تأجيل
    assert snap(app)["alert"] is None
    clock[0] += 200; app.check_alert(); assert app.alert_info is None
    clock[0] += 101; app.check_alert(); assert app.alert_info is not None
    door = app.controller.backend.door
    app.alert_choice("close")                                 # قفل الآن
    pump(app, 0.4)
    assert door.kinds == ["open", "close"]
    clock[0] += 10000; app.check_alert(); assert app.alert_info is None
    lines = log_lines(app)
    assert any("التنبيه | نجح" in l for l in lines)
    assert any("تأجيل" in l for l in lines)


def test_alert_window_closes_when_closed_elsewhere(app):
    no_sensor(app)
    clock = [time.time()]
    app.clock = lambda: clock[0]
    run_until(app, app.dispatch("open", "ui"))
    clock[0] += 601; app.check_alert()
    assert app.alert_info is not None
    run_until(app, app.dispatch("close", "hotkey"))
    app.check_alert()
    assert app.alert_info is None


def test_ipc_into_running_app(app, monkeypatch):
    import ipc
    s = socket_free()
    monkeypatch.setattr(ipc, "PORT", s)
    server = ipc.IpcServer(app.handle_ipc)
    result = []
    t = threading.Thread(target=lambda: result.append(ipc.send("open")))
    t.start()
    end = time.monotonic() + 3
    while t.is_alive() and time.monotonic() < end:
        app.pump(0.01)
    server.close()
    assert result == [(True, "انرسل أمر الفتح")]
    assert "سطر الأوامر | نجح" in log_lines(app)[-1]


def socket_free():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


def test_cli_without_login_does_not_prompt(app):
    app.keyring.delete_password(SERVICE, "login")
    app.hide(); pump(app, 0.05)
    ok, msg = run_until(app, app.dispatch("open", "cli"))
    assert ok is False and "سجّل الدخول" in msg
    assert app.view.visible                        # النافذة انفتحت
    assert snap(app)["login"] is False             # وما طلب إيميل
    assert app.controller.backend.door.kinds == []


def test_status_text_returns_to_ready_after_close(app):
    run_until(app, app.dispatch("close", "ui"))
    pump(app, 0.3)                        # moving_seconds = 0.05
    text = snap(app)["status"]
    assert text.startswith("جاهز · آخر أمر: القفل ")
    assert snap(app)["recent"][0]["text"] == "قفل · من الواجهة"
    assert app.tray.states[-1] == "ready"


def test_calibration_dialog_close_cancels(app):
    app.open_calibration()
    run_until(app, app.start_calibration())
    assert app.calibration is not None
    pump(app, 0.25)
    assert snap(app)["calibration"]["phase"] == "running" and snap(app)["calibration"]["elapsed"] > 0
    app.close_calibration()                                   # زر الإلغاء أو X
    assert app.calibration is None and snap(app)["calibration"] is None
    assert app.settings["full_open_seconds"] is None
    assert any("المعايرة" in l and "أُلغي" in l for l in log_lines(app))


# ---------------- حساس الباب ----------------
def push(app, is_open):
    import asyncio
    door = app.controller.backend.door
    asyncio.run_coroutine_threadsafe(door.push(is_open), app.controller.loop).result(1)
    pump(app, 0.15)


def door_label(app):
    return {True: "الباب: مفتوح", False: "الباب: مغلق", None: "الباب: غير معروف"}[snap(app)["door"]]


def test_door_state_shown_from_sensor(app):
    pump(app, 0.3)
    assert door_label(app) == "الباب: مغلق"
    push(app, True)
    assert door_label(app) == "الباب: مفتوح"
    assert snap(app)["door_since"]
    assert ("Hatch", "الباب انفتح") in app.tray.notes
    push(app, False)
    assert door_label(app) == "الباب: مغلق"
    lines = log_lines(app, sensor=True)
    assert any("حساس الباب | الحساس | - | مفتوح" in l for l in lines)
    assert app.controller.backend.door.calls == []        # القراءة ما حرّكت الباب


def test_sensor_alert_and_auto_dismiss(app):
    clock = [time.time()]
    app.clock = lambda: clock[0]
    pump(app, 0.3)
    push(app, True)                                       # انفتح (من التطبيق الأصلي أو الريموت)
    clock[0] = app.controller.door_changed_at + 601
    app.check_alert()
    assert app.alert_info is not None
    assert any("مفتوح من" in m for _, m in app.tray.notes)
    push(app, False)                                      # انقفل: التنبيه يختفي وحده
    assert snap(app)["alert"] is None
    assert app.controller.backend.door.calls == []


def test_sensor_closed_means_no_alert_even_after_open_command(app):
    clock = [time.time()]
    app.clock = lambda: clock[0]
    pump(app, 0.3)
    run_until(app, app.dispatch("open", "ui"))            # أمر فتح، لكن الحساس يقول مغلق
    clock[0] += 3600
    app.check_alert()
    assert app.alert_info is None


def test_disconnect_makes_door_unknown(app):
    pump(app, 0.3)
    app.forget()
    pump(app, 0.3)
    assert door_label(app) == "الباب: غير معروف"


# ---------------- الواجهة الجديدة: الدخول وأوضاع العرض ----------------
def test_login_form_flow(app):
    app.keyring.delete_password(SERVICE, "login")
    door = app.controller.backend.door
    f = app.dispatch("open", "ui")
    pump(app, 0.1)
    assert snap(app)["login"] is True and door.kinds == []      # ينتظر الإيميل وكلمة المرور
    app.submit_login("  me@example.com ", "pw-12345")
    assert run_until(app, f)[0] is True
    assert door.kinds == ["open"]
    assert json.loads(app.keyring.get_password(SERVICE, "login")) == {
        "email": "me@example.com", "password": "pw-12345"}
    assert snap(app)["login"] is False
    import glob, os
    for path in glob.glob(os.path.join(os.environ["HATCH_HOME"], "*")):
        text = open(path, encoding="utf-8", errors="ignore").read()
        assert "pw-12345" not in text and "me@example.com" not in text, path


def test_login_cancel_sends_nothing(app):
    app.keyring.delete_password(SERVICE, "login")
    f = app.dispatch("close", "ui")
    pump(app, 0.05)
    app.cancel_login()
    assert run_until(app, f) == (False, "لم يُسجَّل الدخول")
    assert app.controller.backend.door.kinds == []


def test_newer_command_replaces_waiting_login(app):
    app.keyring.delete_password(SERVICE, "login")
    first = app.dispatch("open", "ui")
    pump(app, 0.05)
    second = app.dispatch("close", "ui")
    pump(app, 0.05)
    assert first.result(0)[0] is None
    app.submit_login("a@b.c", "pw-xyz")
    assert run_until(app, second)[0] is True
    assert app.controller.backend.door.kinds == ["close"]      # الأمر الأحدث فقط


def test_view_modes(app):
    assert snap(app)["mode"] == "main"
    app.set_mode("wide")
    assert app.view.modes[-1] == ("wide", 820, 520, None, None)
    assert Settings()["view_mode"] == "wide"                    # ينحفظ
    app.window_resized(900, 560); app.window_moved(40, 30)
    app.layout_changed("wide")                                  # الصفحة استقرت على العريض
    app.set_mode("mini")
    app.set_mode("wide")
    assert app.view.modes[-1] == ("wide", 900, 560, 40, 30)     # كل وضع يتذكر حجمه ومكانه
    app.set_mode("bogus")
    assert snap(app)["mode"] == "wide"
    app.tray.on_mode("mini")
    pump(app, 0.05)
    assert snap(app)["mode"] == "mini"


def test_size_is_saved_under_the_layout_shown(app):
    """الخطأ القديم: سحب النافذة من الطولي للعريض كان يحفظ حجم العريض تحت الطولي."""
    app.set_mode("main")
    app.window_resized(800, 500)                    # المستخدم يكبّرها بالعرض
    assert "main" not in app.settings["window_places"]     # ما ينحفظ قبل ما تستقر الصفحة
    app.window_moved(100, 100)
    app.layout_changed("wide")                      # الصفحة تحولت للعريض
    places = app.settings["window_places"]
    assert snap(app)["mode"] == "wide" and places["wide"] == [800, 500, 100, 100]
    assert "main" not in places
    app.set_mode("main")
    assert app.view.modes[-1][1:3] == (420, 760)    # الطولي يرجع لحجمه الصحيح


def test_wrong_saved_size_is_ignored(app):
    """حجم قديم محفوظ غلط (حجم عريض تحت الطولي) ما يُستخدم."""
    app.settings["window_places"] = {"main": [800, 500, 10, 10], "wide": [500, 420, 10, 10]}
    assert app.place("main") == (420, 760, 10, 10)
    assert app.place("wide") == (820, 520, 10, 10)
    app.settings["auto_layout"] = False             # بدون تبديل تلقائي: أي حجم مقبول
    assert app.place("main") == (800, 500, 10, 10)


def test_pick_layout_matches_default_sizes():
    from app import DEFAULT_SIZES, FRAME, pick_layout
    for mode, (w, h) in DEFAULT_SIZES.items():
        assert pick_layout(w - FRAME[0], h - FRAME[1], mode) == mode
        assert pick_layout(w, h, mode) == mode      # حتى لو ما فيه إطار (لينكس)


def test_window_never_placed_off_screen():
    import web

    class Sc:
        def __init__(self, x, y, w, h):
            self.x, self.y, self.width, self.height = x, y, w, h

    class FakeWebview:
        screens = [Sc(0, 0, 1920, 1080), Sc(-1280, 0, 1280, 1024)]   # شاشة ثانية يسار

    v = web.WebView(lambda n: n)
    v.webview = FakeWebview
    assert v.safe_position(100, 100, 420, 760) == (100, 100)
    assert v.safe_position(-900, 50, 420, 760) == (-900, 50)          # الشاشة الثانية مقبولة
    assert v.safe_position(5000, 3000, 420, 760) == (750, 160)        # برا الشاشات: النص
    assert v.safe_position(-32000, -32000, 360, 330) == (780, 375)    # مكان «مصغّرة» في ويندوز
    x, y = v.safe_position(1700, 900, 820, 520)                       # الحجم الجديد يطلّعها
    assert x + 820 <= 1920 and y + 520 <= 1080
    FakeWebview.screens = []
    assert v.safe_position(10, 10, 300, 300) == (10, 10)              # ما فيه معلومات: نتركها


class _Ev:
    def __init__(self):
        self._set, self.handlers = False, []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def is_set(self):
        return self._set

    def set(self):
        self._set = True
        for fn in self.handlers:
            fn()


class _Win:
    def __init__(self, hang=False):
        self.hang, self.calls = hang, []
        self.events = type("E", (), {})()
        self.events.closed, self.events.shown = _Ev(), _Ev()
        self.on_top = False

    def run_js(self, script):
        self.calls.append(script)
        if self.hang:
            threading.Event().wait(60)      # الصفحة ما ترد

    def show(self): self.calls.append("show")
    def restore(self): self.calls.append("restore")
    def destroy(self): self.events.closed.set()


def test_page_that_never_answers_does_not_block_settings(monkeypatch):
    import web
    monkeypatch.setattr(web, "JS_TIMEOUT", 0.2)
    made = []

    class FakeWebview:
        windows = []

        @staticmethod
        def create_window(*a, **k):
            w = _Win()
            made.append(w)
            FakeWebview.windows.append(w)
            return w
    v = web.WebView(lambda n: n)
    v.webview, v.window = FakeWebview, _Win(hang=True)
    monkeypatch.setattr(v, "_exec_async", lambda win, script: False)   # نختبر طريق المهلة (بدون تحميل winforms)
    v.app = type("A", (), {"fixed_scale": lambda self: 1})()
    monkeypatch.setattr(web, "build_html", lambda *a, **k: "")
    monkeypatch.setattr(web, "Api", lambda *a, **k: None)
    t0 = time.monotonic()
    assert v._do(("js", "x()"))                        # تعلّق الصفحة: نكمل بعد المهلة
    assert time.monotonic() - t0 < 2
    assert v._do(("settings",)) and len(made) == 1     # الإعدادات تنفتح عادي
    assert v._do(("settings",)) and len(made) == 1     # مفتوحة: نقدّمها بس
    assert "show" in made[0].calls
    FakeWebview.windows.remove(made[0])                # انقفلت بدون ما يوصل الخبر
    assert v._do(("settings",)) and len(made) == 2     # نفتح وحدة جديدة بدل ما نعلق
    made[1].destroy()
    assert v.settings_window is None


def test_snapshot_shows_presets_and_hotkeys(app):
    app.settings["full_open_seconds"] = 24.5
    s = snap(app)
    assert s["presets"] == {"quarter": 6.1, "half": 12.2, "partial": 18.4}
    assert s["hotkeys"]["open"] == "Ctrl+Alt+O"
    app.settings["hotkeys_enabled"] = False
    assert snap(app)["hotkeys"] == {}


def test_exit_destroys_window_once(app):
    app.exit()
    app.exit()
    assert app.view.destroyed and app.closing


def test_web_api_forwards_only_known_commands(app):
    from web import Api
    api = Api(app)
    api.command("format_disk")
    api.command("stop", "4")
    pump(app, 0.3)
    assert app.controller.backend.door.kinds == ["close"]   # الإيقاف = نبضة قفل
    assert app.box_text == "4"
    assert not [n for n in vars(api) if not n.startswith("_")]   # الصفحة ما توصل للتطبيق مباشرة


def test_web_api_with_running_loop(app):
    """مثل البرنامج: خيط التطبيق شغال، والصفحة تنتظر نتيجة الإعدادات."""
    from web import Api
    api = Api(app)
    t = threading.Thread(target=app.loop_forever, daemon=True)
    t.start()
    try:
        form = api.get_settings()
        assert form["alert_minutes"] == "10"
        form["alert_minutes"] = "15"
        form["min_interval"] = "1"      # الاختبارات تشتغل بفاصل 0
        assert api.save_settings(form)["ok"] is True
        assert api.ready()["alert_minutes"] == 15
        form["alert_minutes"] = "abc"
        assert api.save_settings(form)["ok"] is False
    finally:
        app.exit()
        t.join(2)
    assert not t.is_alive()



def test_custom_quarter_and_half_seconds(app):
    door = app.controller.backend.door
    form = app.get_settings()
    form.update(min_interval="1", quarter_seconds="0.3", half_seconds="")
    assert "1 إلى 120" in app.save_settings(form)["error"]
    form.update(quarter_seconds="1.5", half_seconds="1.2")
    assert "أكثر من ثواني الربع" in app.save_settings(form)["error"]
    form.update(quarter_seconds="1.0", half_seconds="1.5")
    assert app.save_settings(form)["ok"]
    app.settings["min_interval"] = 0; app.apply_settings()
    s = snap(app)
    assert s["presets"] == {"quarter": 1.0, "half": 1.5, "partial": None}   # بدون معايرة
    ok, _ = run_until(app, app.dispatch("half", "hotkey"), timeout=5)       # النص يشتغل بدون معايرة
    assert ok and 1.4 < door.calls[1][1] - door.calls[0][1] < 2.0
    ok, _ = run_until(app, app.preset(25), timeout=5)
    assert ok and 0.9 < door.calls[3][1] - door.calls[2][1] < 1.5
    assert not run_until(app, app.preset(75))[0]                            # 75% يحتاج معايرة
    app.settings["full_open_seconds"] = 20.0
    assert snap(app)["presets"] == {"quarter": 1.0, "half": 1.5, "partial": 15.0}   # الإعدادات لها الأولوية
    form = app.get_settings()
    assert (form["quarter_seconds"], form["half_seconds"]) == ("1", "1.5")
    form.update(min_interval="1", quarter_seconds="", half_seconds="25")
    assert "أقل من زمن الفتح الكامل" in app.save_settings(form)["error"]
    form.update(half_seconds="")
    assert app.save_settings(form)["ok"]
    assert snap(app)["presets"] == {"quarter": 5.0, "half": 10.0, "partial": 15.0}   # رجع للمعايرة


def test_pill_says_connected_right_after_send(app):
    app.controller.moving_seconds = 60
    run_until(app, app.dispatch("open", "ui"))
    pump(app, 0.1)
    s = snap(app)
    assert (s["conn"], s["conn_text"], s["moving"]) == ("ready", "متصل", True)
    assert app.tray.states[-1] == "moving"          # الأيقونة برتقالي وقت الحركة


def test_font_scale_setting(app):
    form = app.get_settings()
    assert form["ui_scale"] == "auto" and ("1.3", "أكبر 130%") in form["scales"]
    form.update(min_interval="1", ui_scale="1.3")
    assert app.save_settings(form)["ok"]
    assert snap(app)["ui_scale"] == 1.3 and Settings()["ui_scale"] == 1.3
    assert app.place("main")[:2] == (546, 988)                # الحجم الافتراضي يكبر مع الخط
    app.settings["window_places"] = {"main": [420, 760, 0, 0]}
    assert app.place("main")[:2] == (546, 988)                # 420 بخط 130% ما يكفي الطولي
    form.update(ui_scale="2.5")
    assert "حجم الخط" in app.save_settings(form)["error"]
    form.update(ui_scale="auto")
    assert app.save_settings(form)["ok"] and snap(app)["ui_scale"] == "auto"


def test_theme_setting(app):
    form = app.get_settings()
    assert form["theme"] == "night" and snap(app)["theme"] == "night"
    form.update(min_interval="1", theme="remote")
    assert app.save_settings(form)["ok"]
    assert snap(app)["theme"] == "remote" and Settings()["theme"] == "remote"
    assert app.get_settings()["theme"] == "remote"
    form.update(theme="<script>")
    assert "الثيم" in app.save_settings(form)["error"]
    assert Settings()["theme"] == "remote"
    app.settings["theme"] = "neon"                       # ثيم من نسخة قديمة
    assert app.get_settings()["theme"] == "night"
    data = app.export_backup()
    assert data["settings"]["theme"] in ("night", "neon")


def test_settings_button_opens_separate_window(app):
    from web import Api
    Api(app, app.view).open_settings()
    pump(app, 0.05)
    assert app.view.settings_opened == 1


# ---------- الكاميرات ----------
def make_cam_app(monkeypatch, resolver, keyring_extra=None, hidden=False, settings=None,
                 autolive=False):
    """autolive=False: الاختبارات القديمة تبدأ بصورة ثابتة وتشغّل البث بالضغط."""
    monkeypatch.setattr(tray_module, "Tray", FakeTray)
    if not autolive:
        import camhub
        monkeypatch.setattr(camhub.CameraHub, "auto_live", lambda self, *a, **k: None)
    import autostart
    monkeypatch.setattr(autostart, "set_enabled", lambda enabled: None)
    from app import App
    from camera import CameraService
    from test_camera import Source
    sources = []

    def factory():
        src = Source()
        sources.append(src)
        return CameraService(resolver=resolver, frames=src)
    data = {(SERVICE, "login"): json.dumps(LOGIN)}
    data.update(keyring_extra or {})
    settings = settings or Settings()
    if not settings["camera_host"] and settings["cameras"] is None:
        settings["camera_host"] = "192.168.1.50"      # كاميرا قديمة (قبل القائمة) تنتقل للقائمة
    a = App(backend=MockBackend(MockDoor()), settings=settings,
            keyring_module=MemoryKeyring(data), use_hotkeys=False, view=FakeView(),
            camera_factory=factory, start_hidden=hidden)
    return a, sources


def pump_until(app, cond, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.pump(0.02)
        try:
            if cond():
                return True
        except (KeyError, TypeError, IndexError):
            pass
    return False


def cam(a):
    return a.view.snap["camera"]


def test_camera_default_ip_still_then_live_on_click(monkeypatch):
    seen = []
    a, sources = make_cam_app(monkeypatch, lambda c: seen.append(c) or "rtsp://resolved")
    try:
        assert a.settings["cameras"] == [{"id": "1", "name": "كاميرا 1", "host": "192.168.1.50",
                                          "port": 2020, "quality": "sub", "enabled": True, "light": False}]
        assert pump_until(a, lambda: cam(a)["state"] == "still")
        assert seen[0]["host"] == "192.168.1.50" and seen[0]["port"] == 2020
        assert cam(a)["still"] and cam(a)["live_url"] is None and not cam(a)["live"]
        assert sources[0].running == 0                     # ما فيه بث شغال
        t = a.view.snap["cameras"][0]
        assert (t["id"], t["name"], t["state"], t["live"], t["live_url"]) == ("1", "كاميرا 1", "still", False, None)
        assert t["still"] == cam(a)["still"]
        a.camera_action("live")
        a.pump()
        assert cam(a)["live_url"]
        a.camera_action("still")
        a.pump()
        assert cam(a)["live_url"] is None
        a.camera_action("live")
        a.hide()                                          # إخفاء البرنامج يوقف البث
        a.pump()
        assert not a.camera.live
        a.camera_action("live")                           # والنافذة مخفية: ما يشتغل
        assert not a.camera.live
    finally:
        a.exit()


def test_camera_live_turns_off_after_limit(monkeypatch):
    import camhub
    monkeypatch.setattr(camhub, "LIVE_LIMIT", 0.2)
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    a.settings["camera_live_limit"] = True
    try:
        a.camera_action("live")
        assert a.camera.live
        assert pump_until(a, lambda: not a.camera.live, timeout=3)
    finally:
        a.exit()


def test_camera_asks_for_login_once_and_keeps_it_in_keyring(monkeypatch, garage_home):
    from camera import CameraError

    def resolver(c):
        if c["user"] == "admin" and c["password"] == "cam-pass":
            return "rtsp://resolved"
        raise CameraError("الكاميرا تطلب اسم المستخدم وكلمة المرور", auth=True)
    a, _ = make_cam_app(monkeypatch, resolver)
    try:
        assert pump_until(a, lambda: cam(a)["login"])
        assert cam(a)["state"] == "auth" and cam(a)["login_name"] == "كاميرا 1"
        a.cancel_camera_login()
        a.camera_action("refresh")                        # نفس الخطأ: النافذة ما ترجع لحالها
        pump(a, 0.3)
        assert not cam(a)["login"]
        a.camera_action("live")                           # الضغط على الصورة يرجّعها
        a.pump()
        assert cam(a)["login"]
        a.submit_camera_login(" admin ", "cam-pass")
        assert pump_until(a, lambda: cam(a)["state"] == "still")
        assert json.loads(a.keyring.get_password(SERVICE, "camera:1")) == \
            {"user": "admin", "password": "cam-pass"}
        a.settings.save()
        text = (garage_home / "settings.json").read_text(encoding="utf-8")
        assert "cam-pass" not in text and "admin" not in text
        assert "cam-pass" not in json.dumps(a.view.snap) and "cam-pass" not in json.dumps(a.get_settings())
    finally:
        a.exit()


def test_camera_ip_change_from_settings(monkeypatch):
    seen = []
    a, _ = make_cam_app(monkeypatch, lambda c: seen.append(dict(c)) or "rtsp://resolved",
                        {(SERVICE, "camera:1"): json.dumps({"user": "admin", "password": "old"})})
    try:
        assert pump_until(a, lambda: cam(a)["state"] == "still")
        form = a.get_settings()
        c1 = form["cameras"][0]
        assert c1["host"] == "192.168.1.50" and c1["user"] == "admin" and c1["has_password"]
        assert "old" not in json.dumps(form)
        form["min_interval"] = "1"
        c1.update(host="192.168.1.200", password="")
        assert a.save_settings(form)["ok"]
        assert pump_until(a, lambda: seen[-1]["host"] == "192.168.1.200")
        assert seen[-1]["password"] == "old"              # فاضية = نفس كلمة المرور
        assert a.settings["cameras"][0]["host"] == "192.168.1.200"
        for bad in ("192.168.1.50 x", "http//bad", ""):
            r = a.save_settings(dict(form, cameras=[dict(c1, host=bad)]))
            assert not r["ok"] and "كاميرا 1" in r["error"]
        assert not a.save_settings(dict(form, cameras=[dict(c1, port="70000")]))["ok"]
        assert a.save_settings(dict(form, cameras=[dict(c1, enabled=False)]))["ok"]
        a.pump()
        assert a.view.snap["camera"] is None and a.cams.services == {}
        assert a.settings["cameras"][0]["enabled"] is False        # مطفية بس محفوظة
    finally:
        a.exit()


def test_camera_off_when_hidden_at_start(monkeypatch):
    calls = []
    a, _ = make_cam_app(monkeypatch, lambda c: calls.append(1) or "rtsp://resolved", hidden=True)
    try:
        pump(a, 0.3)
        assert calls == []                                # مخفي: ما يتصل بالكاميرا أبداً
        a.show()
        assert pump_until(a, lambda: cam(a)["state"] == "still")
    finally:
        a.exit()


def test_camera_saves_working_port(monkeypatch, garage_home):
    a, _ = make_cam_app(monkeypatch, lambda c: ("rtsp://resolved", 8000) if c["port"] != 8000 else "rtsp://resolved")
    try:
        assert a.settings["cameras"][0]["port"] == 2020          # المنفذ الافتراضي
        assert pump_until(a, lambda: a.settings["cameras"][0]["port"] == 8000)
        saved = json.loads((garage_home / "settings.json").read_text(encoding="utf-8"))
        assert saved["cameras"][0]["port"] == 8000
        assert a.camera.state == "still"
    finally:
        a.exit()


def test_camera_migrates_from_single_camera(monkeypatch, garage_home):
    """الإصدار 2.5: إعدادات كاميرا وحدة ودخول تحت المفتاح camera."""
    (garage_home / "settings.json").write_text(json.dumps(
        {"camera_host": "192.168.1.10", "camera_port": 2020, "camera_enabled": True,
         "camera_quality": "main"}), encoding="utf-8")
    old = json.dumps({"user": "admin", "password": "p"})
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", {(SERVICE, "camera"): old})
    try:
        assert a.settings["cameras"] == [{"id": "1", "name": "كاميرا 1", "host": "192.168.1.10",
                                          "port": 2020, "quality": "main", "enabled": True, "light": False}]
        assert a.keyring.get_password(SERVICE, "camera:1") == old
        assert a.keyring.get_password(SERVICE, "camera") is None
        assert pump_until(a, lambda: cam(a)["state"] == "still")
    finally:
        a.exit()


def test_several_cameras_switch_enable_and_delete(monkeypatch):
    seen = []
    a, sources = make_cam_app(monkeypatch, lambda c: seen.append(c["host"]) or "rtsp://resolved")
    try:
        assert pump_until(a, lambda: cam(a)["state"] == "still")
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"] += [
            {"id": "", "name": "الشارع", "host": "192.168.1.153", "port": "2020", "quality": "sub",
             "enabled": True, "user": "u2", "password": "p2"},
            {"id": "", "name": "الحوش", "host": "192.168.1.154", "port": "2020", "quality": "sub",
             "enabled": False, "user": "", "password": ""}]
        assert a.save_settings(form)["ok"]
        ids = [e["id"] for e in a.settings["cameras"]]
        assert ids == ["1", "2", "3"]
        assert json.loads(a.keyring.get_password(SERVICE, "camera:2")) == {"user": "u2", "password": "p2"}
        # المفعّلة بس: 2 (الحوش مطفية، ما يتصل فيها أبداً)
        assert pump_until(a, lambda: [t["state"] for t in a.view.snap["cameras"]] == ["still", "still"])
        assert [t["name"] for t in a.view.snap["cameras"]] == ["كاميرا 1", "الشارع"]
        assert "192.168.1.154" not in seen and set(a.cams.services) == {"1", "2"}
        # التنقل: البث للمختارة بس
        a.camera_action("live")
        assert a.cams.services["1"].live
        a.camera_action("select", "2")
        a.pump()
        assert cam(a)["id"] == "2" and cam(a)["name"] == "الشارع"
        assert not a.cams.services["1"].live              # القديمة رجعت صورة ثابتة
        a.camera_action("live")
        assert a.cams.services["2"].live and not a.cams.services["1"].live
        a.camera_action("select", "3")                    # مطفية: ما تنختار
        assert cam(a)["id"] == "2"
        # تفعيل الحوش وإطفاء الأولى
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"][0]["enabled"] = False
        form["cameras"][2]["enabled"] = True
        assert a.save_settings(form)["ok"]
        assert pump_until(a, lambda: [t["id"] for t in a.view.snap["cameras"]] == ["2", "3"])
        assert set(a.cams.services) == {"2", "3"}
        # حذف الشارع: ينشال دخوله من keyring، والمختارة تصير الباقية
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"] = [c for c in form["cameras"] if c["id"] != "2"]
        assert a.save_settings(form)["ok"]
        a.pump()
        assert a.keyring.get_password(SERVICE, "camera:2") is None
        assert [e["id"] for e in a.settings["cameras"]] == ["1", "3"]
        assert cam(a)["id"] == "3"
        # أسماء مكررة وأكثر من 8 مرفوضة
        dup = dict(form, cameras=[dict(form["cameras"][0]), dict(form["cameras"][0], id="")])
        assert "مكرر" in a.save_settings(dup)["error"]
        many = [{"id": "", "name": f"ك{i}", "host": "", "enabled": False} for i in range(9)]
        assert "أقصى" in a.save_settings(dict(form, cameras=many))["error"]
        assert a.save_settings(dict(form, cameras=[]))["ok"]       # بدون كاميرات أبداً
        a.pump()
        assert a.view.snap["camera"] is None and a.view.snap["cameras"] == []
    finally:
        a.exit()


def test_grid_mode_keeps_itself_and_lives_per_camera(monkeypatch):
    from app import pick_layout
    assert pick_layout(1294, 704) == "wide"                  # تلقائياً ما يختار الكاميرات
    assert pick_layout(1294, 704, "grid") == "grid"
    assert pick_layout(600, 704, "grid") == "main"           # صغيرة: يرجع للتبديل العادي
    a, sources = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    try:
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"].append({"id": "", "name": "الشارع", "host": "192.168.1.153", "port": "2020",
                                "quality": "sub", "enabled": True, "user": "", "password": ""})
        assert a.save_settings(form)["ok"]
        a.set_mode("grid")
        assert a.view.modes[-1][0] == "grid" and a.settings["view_mode"] == "grid"
        assert pump_until(a, lambda: [t["state"] for t in a.view.snap["cameras"]] == ["still", "still"])
        tabs = a.view.snap["cameras"]
        assert all(t["still"] for t in tabs) and tabs[0]["still_at"]
        a.camera_action("live", "1")
        a.camera_action("live", "2")                         # بثين بنفس الوقت
        a.pump()
        assert [bool(t["live_url"]) for t in a.view.snap["cameras"]] == [True, True]
        a.camera_action("still", "2")
        a.pump()
        assert [t["live"] for t in a.view.snap["cameras"]] == [True, False]
        a.set_mode("main")                                   # تبديل الوضع يرجّع الكل صور
        assert not any(s.live for s in a.cams.services.values())
    finally:
        a.exit()


def test_live_timer_per_camera(monkeypatch):
    import camhub
    monkeypatch.setattr(camhub, "LIVE_LIMIT", 0.3)
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    a.settings["camera_live_limit"] = True
    try:
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"].append({"id": "", "name": "ب", "host": "192.168.1.153", "enabled": True})
        assert a.save_settings(form)["ok"]
        a.camera_action("live", "1")
        a.camera_action("live", "2")                         # الثانية ما تلغي مؤقت الأولى
        assert pump_until(a, lambda: not any(s.live for s in a.cams.services.values()), timeout=3)
    finally:
        a.exit()


def test_memory_trim_when_hidden(monkeypatch):
    import memtrim
    calls = []
    monkeypatch.setattr(memtrim, "trim", lambda: calls.append(1) or True)
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    try:
        a.hide()
        a.after(0, lambda: None)
        import heapq, time as t
        a.timers = [(t.monotonic() - 1, i, fn) if getattr(fn, "__name__", "") == "_trim_if_hidden" else (when, i, fn)
                    for when, i, fn in a.timers]
        heapq.heapify(a.timers)
        a.pump()
        assert calls == [1]
        a.show()
        a._trim_if_hidden()                     # ظاهرة: ما يخفف
        assert calls == [1]
    finally:
        a.exit()


def test_memtrim_safe_everywhere():
    import memtrim
    assert memtrim.trim() in (True, False)


def test_live_stays_on_by_default(monkeypatch):
    import camhub
    monkeypatch.setattr(camhub, "LIVE_LIMIT", 0.2)
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    try:
        assert a.settings["camera_live_limit"] is False
        a.camera_action("live")
        time.sleep(0.6)
        assert a.camera.live
    finally:
        a.exit()


def test_backup_round_trip_without_secrets(monkeypatch, tmp_path):
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    try:
        form = a.get_settings()
        form["min_interval"] = "2.5"
        form["camera_live_limit"] = True
        form["cameras"][0]["user"], form["cameras"][0]["password"] = "admin", "s3cret"
        form["cameras"].append({"id": "", "name": "الشارع", "host": "192.168.1.245", "port": "80",
                                "quality": "main", "enabled": True, "user": "", "password": ""})
        assert a.save_settings(form)["ok"]
        data = a.export_backup()
        text = json.dumps(data, ensure_ascii=False)
        assert "s3cret" not in text and "admin" not in text and "password" not in text
        assert data["app"] == "hatch-backup" and len(data["settings"]["cameras"]) == 2
        # جهاز جديد: إعدادات افتراضية ثم استرجاع
        a.settings["min_interval"] = 1.0
        a.settings["cameras"] = []
        a.settings["camera_live_limit"] = False
        r = a.import_backup(json.loads(text))
        assert r["ok"], r
        assert a.settings["min_interval"] == 2.5 and a.settings["camera_live_limit"] is True
        assert [c["host"] for c in a.settings["cameras"]] == ["192.168.1.50", "192.168.1.245"]
    finally:
        a.exit()


def test_backup_rejects_bad_files(monkeypatch):
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    try:
        assert not a.import_backup({"foo": 1})["ok"]
        assert not a.import_backup([1, 2])["ok"]
        before = a.settings["min_interval"]
        r = a.import_backup({"app": "hatch-backup", "settings": {"min_interval": "abc", "password": "x"}})
        assert not r["ok"] and a.settings["min_interval"] == before
        r = a.import_backup({"app": "hatch-backup", "settings": {"cameras": [{"host": "10.0.0.9"}, "x"],
                                                                   "email": "x@y", "view_mode": "zzz"}})
        assert r["ok"] and a.settings["cameras"][0]["host"] == "10.0.0.9"
        assert "email" not in a.settings.data
    finally:
        a.exit()


def test_live_starts_by_itself(monkeypatch):
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", autolive=True)
    try:
        assert pump_until(a, lambda: a.camera.live and cam(a)["live_url"])
        a.camera_action("still")                     # المستخدم وقّفه: يبقى صورة
        a.auto_live()
        assert not a.camera.live
        a.hide()
        a.show()                                     # ظهرت النافذة: يرجع بث
        assert pump_until(a, lambda: a.camera.live)
    finally:
        a.exit()


def test_live_starts_for_all_cameras_in_grid(monkeypatch):
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", autolive=True)
    try:
        form = a.get_settings()
        form["min_interval"] = "1"
        form["cameras"].append({"id": "", "name": "ب", "host": "192.168.1.153", "enabled": True})
        assert a.save_settings(form)["ok"]
        # الطولي: المختارة بس
        assert pump_until(a, lambda: [s.live for s in a.cams.services.values()] == [True, False])
        a.set_mode("grid")
        assert pump_until(a, lambda: all(s.live for s in a.cams.services.values()))
    finally:
        a.exit()


def test_live_limit_option_turns_auto_live_to_still(monkeypatch):
    import camhub
    monkeypatch.setattr(camhub, "LIVE_LIMIT", 1.5)       # مو أقصر من كذا: الأجهزة البطيئة تفوّت البث
    s = Settings()
    s["camera_live_limit"] = True
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", settings=s, autolive=True)
    try:
        assert pump_until(a, lambda: a.camera.live, timeout=15)
        assert pump_until(a, lambda: not a.camera.live, timeout=15)
        a.auto_live()                                 # ما يرجع يشتغل بعد انتهاء الوقت
        assert not a.camera.live
    finally:
        a.exit()


def test_no_auto_live_when_hidden_at_start(monkeypatch):
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", hidden=True, autolive=True)
    try:
        a.pump(0.3)
        assert not any(s.live for s in a.cams.services.values())
    finally:
        a.exit()


# ---------- تسجيل الكاميرا ----------
class _FakeRec:
    def __init__(self):
        self.started_at = None
        self.path = None

    @property
    def active(self):
        return self.started_at is not None

    def start(self, path, now=None):
        self.path, self.started_at = path, now or time.time()
        return True

    def feed(self, packet, stream):
        pass

    def stop(self):
        path, self.started_at = self.path, None
        return path, ""


def test_camera_record_toggle(monkeypatch, tmp_path):
    import camhub
    import test_camera
    monkeypatch.setattr(camhub, "record_dir", lambda: str(tmp_path))

    class RecSource(test_camera.Source):
        records = True

        def __call__(self, url, max_width, sink=None):
            return super().__call__(url, max_width)
    monkeypatch.setattr(test_camera, "Source", RecSource)
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved")
    events = []
    a.cams.on_record = lambda ev, name, path, err: events.append((ev, path))
    try:
        svc = a.cams.services["1"]
        svc.recorder = _FakeRec()
        a.camera_action("record")
        a.pump()
        assert svc.recording and svc.live and events[0][0] == "started"
        assert cam(a)["rec"] and a.view.snap["cameras"][0]["rec"]
        a.camera_action("still")                     # أثناء التسجيل: البث ما يوقف
        a.pump()
        assert svc.live
        a.camera_action("record", "1")               # ضغطة ثانية: توقف وتحفظ
        a.pump()
        assert not svc.recording and events[-1][0] == "saved"
        assert events[-1][1].startswith(str(tmp_path)) and events[-1][1].endswith(".mp4")
        assert not cam(a)["rec"]
    finally:
        a.exit()


def test_autostart_opens_window_unless_start_minimized(monkeypatch):
    import sys as _sys
    monkeypatch.setattr(_sys, "argv", ["hatch.exe", "--hidden"])
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", hidden=True)
    try:
        assert a.visible
    finally:
        a.exit()
    s = Settings()
    s["start_minimized"] = True
    a, _ = make_cam_app(monkeypatch, lambda c: "rtsp://resolved", hidden=True, settings=s)
    try:
        assert not a.visible
    finally:
        a.exit()


def test_window_position_in_screen_pixels_survives_restart(app, garage_home):
    from web import win_move, win_rect
    assert win_rect(None) is None and win_move(None, 1, 2) is False
    mode = app.settings["view_mode"]
    assert app.window_px() is None
    app.window_moved_px(1250, -8)
    assert app.window_px() == (1250, -8) and app.window_px(mode) == (1250, -8)
    app.remember_place()
    assert Settings()["window_px"][mode] == [1250, -8]


def test_language_setting(app):
    import i18n
    form = app.get_settings()
    assert form["language"] == "ar" and ["en", "English"] in [list(x) for x in form["languages"]]
    form.update(min_interval="1", language="en")
    assert app.save_settings(form)["ok"]
    try:
        assert snap(app)["lang"] == "en" and i18n.tr("فتح") == "Open"
        assert Settings()["language"] == "en"
        form.update(language="zz")
        assert app.save_settings(form)["ok"] and snap(app)["lang"] == "ar"
    finally:
        i18n.set_language("ar")


# ---------------- 2.10: تأكيد الحركة، لقطة الكاميرا، الصوت ----------------
@pytest.fixture
def sounds(monkeypatch):
    import sound
    played = []
    monkeypatch.setattr(sound, "play", lambda kind: played.append(kind) or True)
    return played


def test_door_that_did_not_move_warns_once_without_resending(app, sounds):
    app.move_wait = lambda: 0.2
    pump(app, 0.3)                                       # الحساس: مغلق
    assert run_until(app, app.dispatch("open", "ui"))[0] is True
    pump(app, 0.5)                                       # الحساس ما تغيّر
    door = app.controller.backend.door
    assert [k for k, _ in door.calls] == ["open"]        # ما انعاد الأمر
    assert any(t == "الباب ما تحرك" for t, _ in app.tray.notes)
    assert any(m[1] == "الباب ما تحرك" for m in app.view.messages)
    last = app.log.entries()[1][-1]
    assert last["a"] == "تأكيد الحركة" and last["st"] == "failed" and "الفتح" in last["d"]
    assert sounds == ["warn"]
    pump(app, 0.4)
    assert sum(t == "الباب ما تحرك" for t, _ in app.tray.notes) == 1


def test_door_that_moved_gives_no_warning_and_plays_open_sound(app, sounds):
    app.move_wait = lambda: 0.3
    pump(app, 0.3)
    run_until(app, app.dispatch("open", "ui"))
    push(app, True)                                      # الحساس شاف الباب ينفتح
    pump(app, 0.4)
    assert not any(t == "الباب ما تحرك" for t, _ in app.tray.notes)
    assert sounds == ["open"]
    push(app, False)
    assert sounds == ["open"]                            # القفل بدون صوت


def test_move_check_skipped_without_sensor_or_when_off_or_after_stop(app, sounds):
    app.move_wait = lambda: 0.15
    pump(app, 0.3)
    app.settings["verify_move"] = False
    run_until(app, app.dispatch("open", "ui"))
    pump(app, 0.3)
    app.settings["verify_move"] = True
    run_until(app, app.dispatch("close", "ui"))           # مقفل أصلاً: ما فيه شي ننتظره
    run_until(app, app.dispatch("open", "ui"))
    run_until(app, app.dispatch("stop", "ui"))            # وقّفته بنفسك
    pump(app, 0.3)
    assert not any(t == "الباب ما تحرك" for t, _ in app.tray.notes)
    app.settings["door_sound"] = False
    push(app, True)
    assert sounds == []


def test_snapshot_with_each_door_operation(app, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "SNAP_AFTER_CMD", 0.01)
    monkeypatch.setattr(app_module, "SNAP_AFTER_SENSOR", 0.01)
    shots = []
    monkeypatch.setattr(app.cams, "can_snap", lambda: True)
    monkeypatch.setattr(app.cams, "capture", lambda name: shots.append(name) or True)
    pump(app, 0.3)
    run_until(app, app.dispatch("close", "hotkey"))
    push(app, True)
    pump(app, 0.1)
    e = app.log.entries()[1]
    cmd = [r for r in e if r["a"] == "close"][-1]
    sensor = [r for r in e if r["a"] == "حساس الباب" and r["d"] == "مفتوح"][-1]
    assert cmd.get("img") and sensor.get("img") and cmd["img"] != sensor["img"]
    assert set(shots) == {cmd["img"], sensor["img"]}
    app.settings["door_snapshots"] = False
    run_until(app, app.dispatch("open", "ui"))
    pump(app, 0.1)
    assert "img" not in app.log.entries()[1][-1] and len(shots) == 2


def test_rejected_command_has_no_snapshot(app, monkeypatch):
    monkeypatch.setattr(app.cams, "can_snap", lambda: True)
    shots = []
    monkeypatch.setattr(app.cams, "capture", lambda name: shots.append(name))
    app.log.on_result("open", "ui", "rejected", "x")
    app._log_result("open", "ui", "rejected", "x")
    pump(app, 0.1)
    assert shots == [] and "img" not in app.log.entries()[1][-1]


def test_js_toggles_match_form_toggles():
    import os
    import re
    import forms
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "webui", "app.js"),
              encoding="utf-8").read()
    block = re.search(r"const TOGGLES = \[([^\]]*)\]", js).group(1)
    assert re.findall(r'"(\w+)"', block) == forms.TOGGLES


def test_sound_files_are_generated(garage_home):
    import wave
    import sound
    p = sound.ensure("open")
    with wave.open(p) as w:
        assert w.getframerate() == sound.RATE and w.getnframes() > 1000
    assert sound.play("nope") is False


# ---------------- 2.11: الغياب، المقطع، الإشعار بأزرار، الملخص، النسخة الكاملة ----------------
def test_away_mode_alarm_only_when_opened_outside_the_program(app, sounds, monkeypatch):
    clips = []
    monkeypatch.setattr(app.cams, "clip", lambda s: clips.append(s))
    pump(app, 0.3)
    app.set_away(True)
    assert app.settings["away_mode"] and snap(app)["away"] is True
    push(app, True)                                       # ريموت / زر الجدار: من برا البرنامج
    assert sounds == ["alarm"] and clips == [10]
    assert any(t == "الباب انفتح!" for t, _ in app.tray.notes)
    assert app.toast_info is None or app.toast_info["kind"] == "away"
    assert app.log.entries()[1][-1]["a"] == "تنبيه الغياب"
    push(app, False)
    run_until(app, app.dispatch("open", "ui"))            # من البرنامج: ما فيه إنذار
    push(app, True)
    assert sounds == ["alarm", "open"] and clips == [10]
    assert app.controller.backend.door.kinds == ["open"]  # الإنذار ما أرسل أي أمر


def test_toast_close_sends_close_once_only_on_click(app, monkeypatch):
    sent = []
    monkeypatch.setattr(app, "dispatch", lambda cmd, src: sent.append((cmd, src)))
    app.view.toast = lambda info: None
    app.view.close_toast = lambda: None
    app.visible = False
    assert app.show_toast("away", "t", "x", None, [["close", "اقفل الآن"], ["ok", "تمام"]])
    tid = app.toast_info["id"]
    assert sent == []                                     # ما ينرسل شي بدون ضغطة
    app.toast_choice(tid, "close")
    app.toast_choice(tid, "close")                        # ضغطة ثانية: الإشعار انقفل
    assert sent == [("close", "alert")] and app.toast_info is None
    assert app.show_toast("nomove", "t", "x") and not app.visible
    app.visible = True
    assert not app.show_toast("nomove", "t", "x")         # النافذة ظاهرة: يكفي اللي فيها


def test_long_open_alert_uses_toast_when_hidden(app, monkeypatch):
    shown = []
    app.view.toast = lambda info: shown.append(info["kind"])
    app.view.close_toast = lambda: shown.append("closed")
    clock = [time.time()]
    app.clock = lambda: clock[0]
    pump(app, 0.3)
    app.visible = False
    push(app, True)
    clock[0] = app.controller.door_changed_at + 601
    app.check_alert()
    assert shown == ["alert"] and app.alert_info
    assert [b[0] for b in app.toast_info["buttons"]] == ["close", "snooze", "ignore"]
    push(app, False)                                      # انقفل: الإشعار يروح
    assert "closed" in shown and app.toast_info is None


def test_startup_summary(app):
    import app as app_module
    app.summary_done = False
    yesterday = time.time() - 86400
    text = app.startup_summary(True, {"t": yesterday, "door": False})
    assert "آخر تشغيل: أمس" in text and "كان مقفل، الحين مفتوح" in text
    assert app.startup_summary(True, {"t": yesterday, "door": False}) is None   # مرة وحدة
    app.summary_done = False
    assert "مفتوح مثل ما كان" in app.startup_summary(True, {"t": time.time(), "door": True})
    app.summary_done = False
    assert app.startup_summary(False, {}) is None
    assert app_module.when_text(time.time()).startswith("اليوم ")


def test_state_saved_for_next_summary(app):
    import app as app_module
    pump(app, 0.3)
    push(app, True)
    st = app_module.load_state()
    assert st["door"] is True and abs(st["t"] - time.time()) < 5


def test_open_clip_only_plain_mp4_names(app, monkeypatch, tmp_path):
    import camhub
    monkeypatch.setattr(camhub, "record_dir", lambda: str(tmp_path))
    (tmp_path / "a.mp4").write_bytes(b"x")
    assert app.open_clip("../a.mp4") is False and app.open_clip("a.exe") is False
    assert app.open_clip(str(tmp_path / "a.mp4")) is False
    assert app.open_clip("a.mp4") is True
    assert app.open_clip("missing.mp4") is False


def test_full_backup_zip_roundtrip(app, tmp_path):
    import os
    import backup
    import camhub
    os.makedirs(camhub.snap_dir(), exist_ok=True)
    name = camhub.snap_name()
    with open(camhub.snap_path(name), "wb") as f:
        f.write(b"\xff\xd8jpeg")
    app.log.write("open", "ui", "ok", img=name)
    path = str(tmp_path / "b.zip")
    counts = backup.write_zip(path, app.export_backup(), app.log)
    assert counts == {"entries": len(app.log.entries()[1]), "snaps": 1}
    import zipfile
    with zipfile.ZipFile(path) as z:
        text = z.read("backup.json").decode("utf-8")
    assert "password" not in text and LOGIN["password"] not in text
    # جهاز جديد: سجل ولقطات فاضية
    os.remove(camhub.snap_path(name))
    os.remove(app.log.json_path)
    app.log._cache = None
    data, extras = backup.read(path)
    data["settings"]["min_interval"] = 1.5      # الاختبارات تستخدم فاصل أقصر
    result = app.import_backup(data)
    assert extras and result["ok"], result
    added = backup.restore_extras(path, app.log)
    assert added["snaps"] == 1 and added["entries"] >= 1
    assert os.path.exists(camhub.snap_path(name))
    assert backup.restore_extras(path, app.log)["entries"] == 0          # ما يتكرر


def test_backup_zip_ignores_bad_names(app, tmp_path):
    import zipfile
    import backup
    path = str(tmp_path / "evil.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("backup.json", json.dumps(app.export_backup()))
        z.writestr("snaps/../../evil.jpg", b"x")
        z.writestr("snaps/x.jpg", b"x")
    assert backup.restore_extras(path, app.log) == {"entries": 0, "snaps": 0}
    assert not (tmp_path / "evil.jpg").exists()


def test_tray_away_toggle(app):
    t = app.tray
    t.on_away()
    pump(app, 0.1)
    assert app.settings["away_mode"] is True and t.away() is True
    t.on_away()
    pump(app, 0.1)
    assert app.settings["away_mode"] is False


def test_new_install_has_no_camera(app):
    assert app.settings["cameras"] == [] and app.settings["camera_host"] == ""


# ---------------- نقل بيانات النسخة السابقة ----------------
def test_old_garage_folder_moves_to_hatch(monkeypatch, tmp_path):
    import settings as settings_module
    monkeypatch.delenv("HATCH_HOME", raising=False)
    monkeypatch.setattr(settings_module, "_moved", set())
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(settings_module.os.path, "expanduser", lambda p: str(tmp_path))
    old = tmp_path / "Garage"
    old.mkdir()
    (old / "settings.json").write_text("{}", encoding="utf-8")
    new = settings_module.app_dir()
    assert new == str(tmp_path / "Hatch") and (tmp_path / "Hatch" / "settings.json").exists()
    assert not old.exists()


def test_keyring_moves_from_old_service():
    from settings import OLD_SERVICE, migrate_keyring
    kr = MemoryKeyring({(OLD_SERVICE, "login"): json.dumps(LOGIN), (OLD_SERVICE, "camera:2"): "c",
                        (OLD_SERVICE, "seconds"): "4", (SERVICE, "seconds"): "6"})
    migrate_keyring(kr, [{"id": "2"}])
    assert json.loads(kr.get_password(SERVICE, "login")) == LOGIN
    assert kr.get_password(SERVICE, "camera:2") == "c"
    assert kr.get_password(SERVICE, "seconds") == "6"                 # الجديد ما يتغير
    assert all(kr.get_password(OLD_SERVICE, k) is None for k in ("login", "camera:2", "seconds"))


def test_old_backup_name_still_imports(app):
    data = app.export_backup()
    data["app"] = "garage-backup"
    data["settings"]["min_interval"] = 1.5
    assert app.import_backup(data)["ok"]


def test_old_text_log_renamed(garage_home):
    from oplog import OpLog
    (garage_home / "garage.log").write_text("x\n", encoding="utf-8")
    log = OpLog()
    assert log.path.endswith("hatch.log") and (garage_home / "hatch.log").exists()


def test_stale_did_not_move_window_clears_when_sensor_later_sees_movement(app, sounds):
    shown = []
    app.view.toast = lambda info: shown.append(info["kind"])
    app.view.close_toast = lambda: shown.append("closed")
    app.move_wait = lambda: 0.2
    pump(app, 0.3)
    run_until(app, app.dispatch("open", "ui"))
    app.visible = False
    pump(app, 0.5)                                       # الحساس ما تغيّر: تنبيه
    assert shown == ["nomove"] and app.toast_info["kind"] == "nomove"
    push(app, True)                                      # بعدين الحساس شاف الحركة
    assert shown[-1] == "closed" and app.toast_info is None
    assert app.log.entries()[1][-1]["d"] == "الحساس شاف الحركة بعد التنبيه" or \
        any(e["d"] == "الحساس شاف الحركة بعد التنبيه" for e in app.log.entries()[1])
    assert [k for k, _ in app.controller.backend.door.calls] == ["open"]   # ولا أمر زيادة


def test_open_sound_is_soft_and_regenerates_when_changed(garage_home):
    import os
    import sound
    old = os.path.join(os.path.dirname(sound.path("open")), "sound-open.wav")
    open(old, "wb").write(b"x")                              # ملف النغمة القديمة المزعجة
    p = sound.ensure("open")
    assert p != old and os.path.exists(p) and not os.path.exists(old)
    loud = max(abs(v) for v in sound.samples(sound.TONES["warn"]))
    soft = max(abs(v) for v in sound.samples(sound.TONES["open"]))
    assert soft < loud / 3
