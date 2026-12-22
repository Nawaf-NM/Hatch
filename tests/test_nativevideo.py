import threading
import time

from nativevideo import NativeVideo, Pointer, View, fit


class FakeSvc:
    def __init__(self):
        self.live, self._viewers, self._latest_no = True, 0, 0
        self.cond = threading.Condition()

    def _viewer(self, d):
        self._viewers += d

    def push(self):
        with self.cond:
            self._latest_no += 1
            self.cond.notify_all()

    def wait_frame(self, after, timeout=1.0):
        with self.cond:
            if self._latest_no <= after:
                self.cond.wait(timeout)
            return (self._latest_no, b"jpg") if self._latest_no > after else None


class FakeBackend:
    def __init__(self):
        self.calls = []

    def place(self, cid, r): self.calls.append(("place", cid, r))
    def hide(self, cid): self.calls.append(("hide", cid))
    def frame(self, cid, j): self.calls.append(("frame", cid))
    def close(self): self.calls.append(("close",))


def until(cond, t=3):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_view_zoom_keeps_point_and_clamps():
    v = View()
    v.wheel(2, 0.5, 0.5)
    assert round(v.z, 2) == 1.44
    # النقطة اللي تحت المؤشر في النص تبقى في النص
    assert abs(v.fx + 0.5 / v.z - 0.5) < 1e-9
    v.wheel(50, 0, 0)
    assert v.z == 8.0
    v.drag(-10, -10)
    assert v.fx == v.fy == 1 - 1 / 8
    v.wheel(-100, 0.3, 0.3)
    assert (v.z, v.fx, v.fy) == (1.0, 0.0, 0.0)


def test_fit_contain_and_source():
    v = View()
    dest, src = fit(1280, 720, 640, 480, v)
    assert dest == (0, 60, 640, 360) and src == (0, 0, 1280, 720)
    v.z, v.fx = 2.0, 0.5
    assert fit(1280, 720, 640, 480, v)[1] == (640, 0, 640, 360)


def test_pointer_click_vs_drag():
    p = Pointer()
    p.press(10, 10)
    assert p.move(12, 11) is None and p.release() is True
    p.press(10, 10)
    assert p.move(30, 10) == (20, 0) and p.release() is False


def test_native_shows_after_first_frame_and_stops():
    svc, be = FakeSvc(), FakeBackend()
    clicks = []
    nv = NativeVideo(be, lambda cid: svc if cid == "1" else None, clicks.append)
    nv.set_rects([{"cid": "1", "key": "g:1", "x": 10, "y": 20, "w": 100, "h": 50}], 1.5)
    assert until(lambda: svc._viewers == 1)
    assert not any(c[0] == "place" for c in be.calls)        # قبل أول صورة: الصورة الثابتة
    svc.push()
    assert until(lambda: ("place", "1", (15, 30, 150, 75)) in be.calls)
    nv.on_click("1")
    assert clicks == [] and until(lambda: clicks == ["1"])
    nv.set_rects([], 1)
    assert until(lambda: svc._viewers == 0) and ("hide", "1") in be.calls


def test_native_ignores_not_live_and_bad_items():
    svc, be = FakeSvc(), FakeBackend()
    svc.live = False
    nv = NativeVideo(be, lambda cid: svc, lambda c: None)
    nv.set_rects([{"cid": "1", "x": 0, "y": 0, "w": 100, "h": 100}, {"cid": "2"}, "x"], 1)
    time.sleep(0.1)
    assert svc._viewers == 0 and not nv.rects


def test_stream_end_hides_box():
    svc, be = FakeSvc(), FakeBackend()
    nv = NativeVideo(be, lambda cid: svc, lambda c: None)
    nv.set_rects([{"cid": "1", "x": 0, "y": 0, "w": 100, "h": 100}], 1)
    svc.push()
    assert until(lambda: "1" in nv.shown)
    svc.live = False
    svc.push()
    assert until(lambda: ("hide", "1") in be.calls and svc._viewers == 0)
    assert not nv.rects


def test_double_click_goes_full_and_does_not_stop():
    svc, be = FakeSvc(), FakeBackend()
    clicks, fulls = [], []
    nv = NativeVideo(be, lambda cid: svc, clicks.append, fulls.append)
    nv.on_click("1")          # أول ضغطة من الضغطتين
    nv.on_double("1")
    nv.on_click("1")          # ثاني ضغطة (ويندوز يرسلها بعد الضغطتين)
    time.sleep(0.7)
    assert fulls == ["1"] and clicks == []
    nv.on_click("1")
    assert until(lambda: clicks == ["1"])


def test_right_click_resets_zoom():
    nv = NativeVideo(FakeBackend(), lambda cid: None, lambda c: None)
    nv.on_wheel("1", 3, 0.5, 0.5)
    assert nv.view("1").z > 1
    nv.on_reset("1")
    assert nv.view("1").z == 1


class FakeImg:
    def __init__(self, tag):
        self.tag, self.disposed = tag, False

    def Dispose(self):
        self.disposed = True


def winforms_without_windows():
    """منطق خيط الرسم في WinFormsBackend بدون .NET: الفك والرسم والواجهة مستبدلة."""
    import nativevideo
    b = nativevideo.WinFormsBackend.__new__(nativevideo.WinFormsBackend)
    b.owner = None
    b.boxes, b.shown_bmp, b.raw, b.sizes, b.ready = {}, {}, {}, {}, {}
    b.dirty, b.paused, b.closed = set(), 0, False
    b.cond = threading.Condition()
    b.rendered, b.posted = [], []
    b._render = lambda cid, raw, size: (b.rendered.append((cid, raw.tag, size)), FakeImg("out"))[1]
    b._ui = lambda fn: b.posted.append(fn)
    threading.Thread(target=b._worker, daemon=True).start()
    return b


def feed(b, cid, tag):
    with b.cond:
        b.raw[cid] = FakeImg(tag)
        b.dirty.add(cid)
        b.cond.notify()


def test_draw_thread_coalesces_and_pauses_while_moving():
    b = winforms_without_windows()
    b.sizes["1"] = (320, 180)
    b.pause(True)                               # المستخدم يسحب النافذة
    feed(b, "1", "a")
    feed(b, "1", "b")
    time.sleep(0.2)
    assert b.rendered == [] and b.posted == []  # ولا شغلة على خيط الواجهة
    b.pause(False)
    assert until(lambda: len(b.posted) == 1)
    assert b.rendered == [("1", "b", (320, 180))]   # آخر صورة بس
    feed(b, "1", "c")                           # قبل ما تنلصق: تتبدل، ما نطلب لصق ثاني
    assert until(lambda: len(b.rendered) == 2)
    time.sleep(0.1)
    assert len(b.posted) == 1 and b.ready["1"].tag == "out"
    b.hide.__func__                              # موجودة
    with b.cond:
        b.closed = True
        b.cond.notify()


def test_pause_counts_two_windows():
    b = winforms_without_windows()
    b.sizes["1"] = (100, 100)
    b.pause(True)
    b.pause(True)                               # الإعدادات والنافذة الرئيسية
    b.pause(False)
    feed(b, "1", "a")
    time.sleep(0.15)
    assert b.rendered == []
    b.pause(False)
    assert until(lambda: b.rendered)
    b.pause(False)                              # زيادة: ما ينزل تحت الصفر
    assert b.paused == 0
    with b.cond:
        b.closed = True
        b.cond.notify()


def test_stream_stats_rates_and_behind():
    from camera import StreamStats
    st = StreamStats()
    st.t -= 2.5                                  # كأن مرت ثانيتين ونص
    for i in range(30):
        st.frame(i / 15)
    st.converted_one(0.008)
    assert st.rates is not None and st.rates[0] > 0
    # الكاميرا تقدمت 10 ثواني والبرنامج ما وصله إلا بعد 13: متأخر 3
    st2 = StreamStats()
    st2.frame(0.0)
    st2.first = (st2.first[0] - 13, 0.0)
    st2.frame(10.0)
    assert round(st2.behind) == 3


def test_stats_text_only_when_enabled():
    class Svc:
        live = True
        stats = type("S", (), {"rates": (15.0, 15.0, 7.0, 0.2)})()
    on = [False]
    nv = NativeVideo(FakeBackend(), lambda cid: Svc(), lambda c: None, show_stats=lambda: on[0])
    assert nv.stats_text("1") == ""
    on[0] = True
    text = nv.stats_text("1")
    assert "الكاميرا 15" in text and "متأخر 0.2 ث" in text


def test_native_theme_badge_and_round_corners():
    svc, be = FakeSvc(), FakeBackend()
    theme = ["night"]
    nv = NativeVideo(be, lambda cid: svc, lambda c: None, theme=lambda: theme[0])
    assert nv.live_badge()[0] == "● مباشر"
    theme[0] = "remote"                                        # نفس النص (ما فيه تسجيل)، لون مختلف
    assert nv.live_badge() == ("● مباشر", (235, 217, 43, 43))
    theme[0] = "شي غريب"
    assert nv.live_badge()[0] == "● مباشر"
    item = {"cid": "1", "key": "g:1", "x": 0, "y": 0, "w": 100, "h": 50, "r": 12}
    nv.set_rects([item], 2)
    svc.push()
    assert until(lambda: any(c[0] == "place" for c in be.calls)) and nv.corner("1") == 24
    n = sum(c[0] == "place" for c in be.calls)
    nv.set_rects([dict(item, r=999)], 2)                       # حد أعلى، ونفس المكان: يعيد الرسم بالزوايا الجديدة
    assert nv.corner("1") == 160 and sum(c[0] == "place" for c in be.calls) == n + 1
    nv.set_rects([dict(item, r="x")], 2)                       # قيمة خربانة: يتجاهل العنصر
    assert until(lambda: svc._viewers == 0)
    nv.close()
