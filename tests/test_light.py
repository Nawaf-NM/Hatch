"""نور الكاميرا: يشتغل مع فتح الباب بالليل ويطفي مع القفل، وزر 💡. بكاميرا وهمية."""
import datetime
import json
import time

import camlight
import forms
from settings import SERVICE, Settings
from test_app import FakeTray, FakeView, LOGIN, MemoryKeyring, MockBackend, MockDoor, push, pump
import tray as tray_module


class FakeLight:
    def __init__(self, host, password, fail=None):
        self.host, self.password, self.calls, self.fail = host, password, [], fail

    def set(self, on):
        if self.fail:
            raise camlight.LightError(self.fail)
        self.calls.append(on)


class Log:
    def __init__(self):
        self.rows = []

    def write(self, *a, **k):
        self.rows.append(a)


def make_lights(fail=None):
    made, log = [], Log()

    def factory(host, password):
        made.append(FakeLight(host, password, fail))
        return made[-1]
    ls = camlight.Lights(post=lambda fn, *a: fn(*a), log=log, factory=factory, spawn=lambda fn: fn())
    ls.configure([("1", "192.168.2.152", "pw")])
    return ls, made, log


# ---------------- المدير ----------------
def test_door_opens_at_night_turns_light_on_and_closing_turns_it_off():
    ls, made, log = make_lights()
    ls.door(True, night=True)
    assert made[0].calls == [True] and ls.info("1")["on"] is True
    ls.door(False, night=False)
    assert made[0].calls == [True, False] and ls.info("1")["on"] is False
    assert [r[3] for r in log.rows] == ["اشتغل مع فتح الباب", "طفى بعد قفل الباب"]


def test_daytime_opening_leaves_the_light_alone():
    ls, made, _ = make_lights()
    ls.door(True, night=False)
    ls.door(False, night=False)
    assert made[0].calls == []


def test_light_turned_on_by_hand_stays_on_when_door_closes():
    ls, made, _ = make_lights()
    assert ls.toggle("1") is True
    assert made[0].calls == [True]
    ls.door(True, night=True)                  # كان شغال: ما نعيد ولا نعتبره «مع الباب»
    ls.door(False, night=True)
    assert made[0].calls == [True]
    ls.toggle("1")
    assert made[0].calls == [True, False]


def test_turning_off_by_hand_after_auto_on_cancels_the_auto_off():
    ls, made, _ = make_lights()
    ls.door(True, night=True)
    ls.toggle("1")                             # طفاه بيده
    ls.door(False, night=True)
    assert made[0].calls == [True, False]


def test_errors_show_on_the_button_and_are_logged_once():
    ls, made, log = make_lights(fail="الكاميرا ما ردت")
    ls.door(True, night=True)
    ls.toggle("1")
    assert ls.info("1") == {"on": None, "busy": False, "error": "الكاميرا ما ردت"}
    assert [r[2] for r in log.rows] == ["failed"]


def test_configure_drops_removed_cameras_and_reconnects_changed_ones():
    ls, made, _ = make_lights()
    ls.configure([("1", "192.168.2.152", "pw")])
    assert len(made) == 1                      # بدون تغيير: نفس الاتصال
    ls.configure([("1", "192.168.2.160", "pw")])
    assert len(made) == 2 and made[1].host == "192.168.2.160"
    ls.configure([])
    assert ls.info("1") is None and ls.toggle("1") is False


def test_requests_run_in_order_on_one_worker():
    made = []

    def factory(host, password):
        made.append(FakeLight(host, password))
        return made[-1]
    done = []
    ls = camlight.Lights(post=lambda fn, *a: (fn(*a), done.append(1)), log=Log(), factory=factory)
    ls.configure([("1", "h", "pw")])
    ls.door(True, night=True)
    ls.door(False, night=True)
    end = time.monotonic() + 3
    while len(done) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert made[0].calls == [True, False]


# ---------------- الليل ----------------
def test_sunset_and_sunrise_for_riyadh():
    rise, sset = camlight.sun_times(datetime.date(2026, 6, 21), 24.71, 46.67, 3)
    assert abs(rise - (5 + 4 / 60)) < 0.15 and abs(sset - (18 + 45 / 60)) < 0.15
    tz = datetime.timezone(datetime.timedelta(hours=3))
    at = lambda h, m=0: datetime.datetime(2026, 6, 21, h, m, tzinfo=tz)
    assert camlight.is_night(at(21), 24.71, 46.67)
    assert camlight.is_night(at(4), 24.71, 46.67)
    assert not camlight.is_night(at(12), 24.71, 46.67)
    assert camlight.is_night(at(18, 30), 24.71, 46.67)          # الغبشة قبل الغروب بـ 20 دقيقة
    assert not camlight.is_night(at(17), "", "")                # بدون موقع: من المنطقة الزمنية


def test_place_falls_back_to_time_zone():
    tz = datetime.timezone(datetime.timedelta(hours=3))
    assert camlight.place("", "", datetime.datetime(2026, 1, 1, tzinfo=tz)) == (24.0, 45.0)
    assert camlight.place("21.5", "39.2") == (21.5, 39.2)
    assert camlight.place("200", "39") != (200.0, 39.0)


# ---------------- الإعدادات ----------------
CAM = {"id": "1", "name": "قراج", "host": "192.168.2.152", "port": "2020", "quality": "sub",
       "enabled": True, "user": "u", "password": ""}


def test_light_needs_the_app_password_once_and_keeps_it():
    current = [{"id": "1", "name": "قراج", "host": "192.168.2.152", "port": 2020, "quality": "sub",
                "enabled": True, "light": False}]
    login = lambda cid: ("u", "p")
    try:
        forms.validate_cameras([dict(CAM, light=True)], current, login)
        assert False, "لازم يطلب كلمة المرور"
    except ValueError as e:
        assert "حساب التطبيق" in str(e)
    entries, _, _, lights = forms.validate_cameras([dict(CAM, light=True, light_password="cloud")],
                                                   current, login)
    assert entries[0]["light"] is True and lights == {"1": "cloud"}
    entries, _, _, lights = forms.validate_cameras([dict(CAM, light=True)], current, login,
                                                   lambda cid: "cloud")
    assert lights == {}                        # فاضية = نفس المحفوظة
    form = forms.cameras_form(entries, login, lambda cid: "cloud")
    assert form[0]["has_light_password"] is True and "cloud" not in json.dumps(form)


def test_night_place_validation():
    base = forms.settings_form(Settings())
    ok = forms.validate_settings(dict(base, night_lat="24.71", night_lon="46.67"))
    assert ok["night_lat"] == "24.71" and ok["night_lon"] == "46.67"
    for lat, lon in (("abc", "46"), ("95", "46"), ("24", "")):
        try:
            forms.validate_settings(dict(base, night_lat=lat, night_lon=lon))
            assert False
        except ValueError:
            pass


# ---------------- مع البرنامج ----------------
def make_app(monkeypatch, night=True):
    monkeypatch.setattr(tray_module, "Tray", FakeTray)
    import autostart
    import camhub
    monkeypatch.setattr(autostart, "set_enabled", lambda enabled: None)
    monkeypatch.setattr(camhub.CameraHub, "auto_live", lambda self, *a, **k: None)
    from app import App
    from camera import CameraService
    from test_camera import Source
    s = Settings()
    s["min_interval"] = 0
    s["cameras"] = [{"id": "1", "name": "قراج", "host": "192.168.2.152", "port": 2020,
                     "quality": "sub", "enabled": True, "light": True}]
    kr = MemoryKeyring({(SERVICE, "login"): json.dumps(LOGIN), (SERVICE, "seconds"): "2",
                        (SERVICE, "light:1"): "cloud"})
    made = []

    def light_factory(host, password):
        made.append(FakeLight(host, password))
        return made[-1]
    a = App(backend=MockBackend(MockDoor()), settings=s, keyring_module=kr, use_hotkeys=False,
            view=FakeView(), camera_factory=lambda: CameraService(resolver=lambda c: "rtsp://x",
                                                                  frames=Source()),
            light_factory=light_factory)
    a.night = lambda: night
    return a, made


def settle(app, cond):
    end = time.monotonic() + 3
    while not cond() and time.monotonic() < end:
        app.pump(0.02)
    return cond()


def test_app_turns_camera_light_on_with_the_door_at_night_and_off_when_closed(monkeypatch):
    a, made = make_app(monkeypatch)
    try:
        assert made[0].host == "192.168.2.152" and made[0].password == "cloud"
        pump(a, 0.3)                           # أول قراءة للحساس: ما تشغّل النور
        assert made[0].calls == []
        push(a, True)
        assert settle(a, lambda: made[0].calls == [True])
        assert a.snapshot()["cameras"][0]["light"]["on"] is True
        push(a, False)
        assert settle(a, lambda: made[0].calls == [True, False])
        assert [k for k, _ in a.controller.backend.door.calls] == []    # ولا أمر للباب
    finally:
        a.exit()


def test_app_light_button_and_setting_off(monkeypatch):
    a, made = make_app(monkeypatch)
    try:
        a.settings["door_light"] = False
        pump(a, 0.3)
        push(a, True)
        pump(a, 0.2)
        assert made[0].calls == []
        a.camera_action("light", "1")
        assert settle(a, lambda: made[0].calls == [True])
        push(a, False)                         # شغّله بيده: يبقى
        pump(a, 0.2)
        assert made[0].calls == [True]
    finally:
        a.exit()


# ---------------- الاتصال بالكاميرا ----------------
class FakeTapoCam:
    def __init__(self, white_error=None, flood_error=None):
        self.white_error, self.flood_error, self.calls = white_error, flood_error, []

    def setForceWhitelampState(self, on):
        if self.white_error:
            raise self.white_error
        self.calls.append(("white", on))

    def manualFloodlightOp(self, on):
        if self.flood_error:
            raise self.flood_error
        self.calls.append(("flood", on))


def spot(cam):
    s = camlight.SpotLight("192.168.2.152", "cloud-secret")
    s._camera = lambda: cam
    return s


def test_spotlight_falls_back_to_floodlight_and_remembers_it():
    cam = FakeTapoCam(white_error=Exception("Error: -40106, Response: {'error_code': -40106}"))
    s = spot(cam)
    s.set(True)
    s.set(False)
    assert cam.calls == [("flood", True), ("flood", False)] and s.way == "floodlight"


def test_spotlight_errors_are_explained_without_the_password():
    s = spot(FakeTapoCam(white_error=Exception("Invalid authentication data")))
    try:
        s.set(True)
    except camlight.LightError as e:
        assert "كلمة مرور" in str(e)
    s = spot(FakeTapoCam(white_error=ValueError("strange cloud-secret thing")))
    try:
        s.set(True)
        assert False
    except camlight.LightError as e:
        assert "ValueError" in str(e) and "cloud-secret" not in str(e)


def test_live_video_menu_has_the_light_item():
    import nativevideo
    toggled = []
    nv = nativevideo.NativeVideo.__new__(nativevideo.NativeVideo)
    nv.on_record_cb = None
    nv.on_full_cb = None
    nv.on_reset = lambda cid: None
    nv.on_light_cb = toggled.append
    nv.light_state = lambda cid: {"on": False, "busy": False, "error": ""}
    items = nv.menu_items("1")
    assert items[0][0].endswith("شغّل النور")
    items[0][1]()
    assert toggled == ["1"]
    nv.light_state = lambda cid: None
    assert not any("النور" in t for t, _ in nv.menu_items("1"))


def test_live_video_draws_a_light_button_that_toggles():
    import nativevideo
    toggled = []
    nv = nativevideo.NativeVideo.__new__(nativevideo.NativeVideo)
    nv.scale = 1.0
    nv.on_light_cb = toggled.append
    nv.light_state = lambda cid: {"on": True, "busy": False, "error": ""}
    x, y, s, st = nv.light_button("1", 640, 360)
    assert (x, y, s) == (10, 320, 30) and st["on"] is True
    assert nv.light_hit("1", 640, 360, 25, 335) and not nv.light_hit("1", 640, 360, 320, 180)
    nv.light_click("1")
    assert toggled == ["1"]
    nv.light_state = lambda cid: None
    assert nv.light_button("1", 640, 360) is None and not nv.light_hit("1", 640, 360, 25, 335)


def test_locked_camera_is_left_alone_until_the_time_passes():
    now = [1000.0]
    made, log = [], Log()

    class Locked(FakeLight):
        def set(self, on):
            self.calls.append(on)
            raise camlight.LightError("مقفلة", "locked", 120)

    def factory(host, password):
        made.append(Locked(host, password))
        return made[-1]
    ls = camlight.Lights(post=lambda fn, *a: fn(*a), log=log, factory=factory, spawn=lambda fn: fn(),
                         clock=lambda: now[0])
    ls.configure([("1", "h", "pw")])
    ls.toggle("1")
    assert made[0].calls == [True]
    ls.toggle("1")                              # مقفلة: ولا محاولة، ويقول كم باقي
    ls.door(True, night=True)
    assert made[0].calls == [True] and "بعد 2 دقيقة" in ls.info("1")["error"]
    now[0] += 121
    ls.door(True, night=True)
    assert made[0].calls == [True, True]


def test_wrong_password_stops_automatic_tries_but_not_the_button():
    now = [0.0]
    made = []

    class Wrong(FakeLight):
        def set(self, on):
            self.calls.append(on)
            raise camlight.LightError("غلط", "auth")

    def factory(host, password):
        made.append(Wrong(host, password))
        return made[-1]
    ls = camlight.Lights(post=lambda fn, *a: fn(*a), log=Log(), factory=factory, spawn=lambda fn: fn(),
                         clock=lambda: now[0])
    ls.configure([("1", "h", "pw")])
    ls.door(True, night=True)
    ls.door(False, night=True)
    ls.door(True, night=True)
    assert made[0].calls == [True]
    ls.toggle("1")
    assert made[0].calls == [True, True]


def test_lockout_message_and_kind_from_the_camera():
    e = Exception("Temporary Suspension: Try again in 1700 seconds")
    assert camlight._kind(e) == "locked" and camlight._wait(e) == 1700
    assert "29 دقيقة" in camlight._reason(e)
    assert camlight._kind(Exception("Invalid authentication data")) == "auth"


def test_light_check_writes_readings_and_tries_each_way(tmp_path):
    calls = []

    class Cam:
        def getBasicInfo(self):
            return {"device_info": {"basic_info": {"device_model": "C325WB", "sw_version": "1.2",
                                                   "mac": "AA-BB"}}}

        def getNightVisionModeConfig(self):
            return {"image": {"switch": {"night_vision_mode": "md_night_vision"}}}

        def getNightVisionCapability(self):
            raise Exception("-40106")

        def getWhitelampConfig(self):
            return {"wtl_force_time": "300", "wtl_intensity_level": "5"}

        getWhitelampStatus = getFloodlightCapability = getFloodlightStatus = getAlarmConfig = \
            lambda self: {"ok": 1}

        def executeFunction(self, *a):
            return {"cap": 1}

        def getForceWhitelampState(self):
            return False

        def setForceWhitelampState(self, on):
            calls.append(("white", on))

        def setWhitelampConfig(self, forceTime=False):
            calls.append(("time", forceTime))

        def manualFloodlightOp(self, on):
            raise Exception("-40106 not supported")

    path = tmp_path / "light-check.txt"
    assert camlight.diagnose("h", "cloud-secret", str(path), sleep=lambda s: None, camera=Cam())
    text = path.read_text(encoding="utf-8")
    assert "C325WB" in text and "AA-BB" not in text and "cloud-secret" not in text
    assert "test 1 force white lamp: sent" in text and "test 3 floodlight: ERROR" in text
    assert calls == [("white", True), ("white", False), ("time", 60), ("white", True), ("white", False),
                     ("time", "300")]


class ReverseCam:
    """مثل C325WB: «اعكس» وحالة، بدون «بالقوة»."""
    def __init__(self):
        self.lit, self.reversed = False, 0

    def getWhitelampStatus(self):
        return {"status": 1 if self.lit else 0, "rest_time": 0}

    def reverseWhitelampStatus(self):
        self.lit = not self.lit
        self.reversed += 1

    def setForceWhitelampState(self, on):
        raise Exception("Switch force_wtl_state is not supported by this camera")


def test_reverse_way_sets_the_light_without_double_toggling():
    cam = ReverseCam()
    s = spot(cam)
    s.set(True)
    s.set(True)                                 # مرتين: ما ينعكس مرتين
    assert cam.lit is True and cam.reversed == 1 and s.way == "reverse"
    assert s.get() is True
    s.set(False)
    assert cam.lit is False and cam.reversed == 2


def test_button_follows_the_real_state_after_the_camera_turned_it_off():
    cam = ReverseCam()
    ls = camlight.Lights(post=lambda fn, *a: fn(*a), log=Log(), factory=lambda h, p: spot(cam),
                         spawn=lambda fn: fn())
    ls.configure([("1", "h", "pw")])
    ls.toggle("1")
    assert cam.lit is True and ls.info("1")["on"] is True
    cam.lit = False                             # الكاميرا طفته بنفسها بعد مدتها
    ls.toggle("1")                              # الضغطة تشغّله (مو تطفيه)
    assert cam.lit is True and ls.info("1")["on"] is True
