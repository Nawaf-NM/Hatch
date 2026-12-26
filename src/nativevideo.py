"""عرض البث المباشر برسم مباشر من النظام بدل محرك الصفحة.

محرك الصفحة (WebView2) يحجز مئات الميقات لما يعرض فيديو MJPEG. هنا نحط فوق مربع
الكاميرا مساحة رسم أصلية (WinForms على ويندوز، Qt للتجربة على لينكس) وننقل لها
الصور مباشرة من الكاميرا. الصفحة تحدد المكان فقط (rects)، والصورة الثابتة تبقى في
الصفحة لأنها ما تستهلك شيء.

الزوم بالسكرول والسحب بالزر الأيسر، الضغطة توقف البث، الضغطتين تكبّر/تصغّر المربع،
والزر الأيمن يرجع الزوم. الاسم وشارة «مباشر» ترسم فوق البث هنا.
"""
import threading
import time

from i18n import ltr, tr

ZOOM_MAX = 8.0
ZOOM_STEP = 1.2
DRAG_MIN = 4                   # بكسل: أقل من كذا يعتبر ضغطة مو سحب
CLICK_DELAY = 0.4              # ننتظر قبل ما نوقف البث: يمكن تكون ضغطتين
LIVE_TEXT = "● مباشر"
# شارة البث حسب الثيم: (النص، لون الخلفية ARGB)
BADGES = {
    "remote": (LIVE_TEXT, (235, 217, 43, 43)),
}
DEFAULT_BADGE = (LIVE_TEXT, (230, 192, 57, 43))
REC_COLOR = (240, 214, 31, 31)


class View:
    """حالة الزوم لكاميرا وحدة. fx, fy: ركن المنطقة الظاهرة كنسبة من الصورة (0..1)."""

    def __init__(self):
        self.z, self.fx, self.fy = 1.0, 0.0, 0.0

    def clamp(self):
        m = 1 - 1 / self.z
        self.fx = min(max(self.fx, 0.0), m)
        self.fy = min(max(self.fy, 0.0), m)

    def wheel(self, steps, px, py):
        """steps موجب = تقريب. px, py: مكان المؤشر كنسبة من المساحة (0..1) يبقى ثابت."""
        old = self.z
        self.z = min(max(old * ZOOM_STEP ** steps, 1.0), ZOOM_MAX)
        # النقطة تحت المؤشر: fx + px/old  =  fx' + px/new
        self.fx += px / old - px / self.z
        self.fy += py / old - py / self.z
        self.clamp()

    def drag(self, dx, dy):
        """dx, dy: كنسبة من المساحة."""
        self.fx -= dx / self.z
        self.fy -= dy / self.z
        self.clamp()

    def reset(self):
        self.z, self.fx, self.fy = 1.0, 0.0, 0.0


def fit(iw, ih, w, h, view):
    """وين نرسم الصورة (مثل object-fit:contain) وأي جزء منها.
    يرجع (dest x, y, w, h), (src x, y, w, h)."""
    if iw <= 0 or ih <= 0 or w <= 0 or h <= 0:
        return (0, 0, 0, 0), (0, 0, 0, 0)
    s = min(w / iw, h / ih)
    dw, dh = round(iw * s), round(ih * s)
    dx, dy = (w - dw) // 2, (h - dh) // 2
    sw, sh = iw / view.z, ih / view.z
    return (dx, dy, dw, dh), (view.fx * iw, view.fy * ih, sw, sh)


class NativeVideo:
    """يربط مربعات الصفحة بمساحات الرسم ويغذيها بالصور.

    services: دالة cid -> CameraService أو None.
    backend: فيه place(cid, rect) / hide(cid) / frame(cid, jpeg) / close() ويستدعي
             on_wheel / on_drag / on_click / on_double من خيط الواجهة.
    on_click(cid): الضغط على البث = رجوع للصورة الثابتة (مثل الصفحة).
    """

    def __init__(self, backend, services, on_click, on_full=None, show_stats=lambda: False,
                 theme=lambda: "night", on_record=None, rec_since=lambda cid: None, clock=time.time,
                 on_light=None, light_state=lambda cid: None):
        self.backend = backend
        self.on_light_cb = on_light            # زر النور مخفي تحت البث: من القائمة والشارة
        self.light_state = light_state
        self.on_record_cb = on_record
        self.rec_since = rec_since
        self.clock = clock
        self.theme = theme
        self.radius = {}               # cid -> نصف قطر الزوايا (بكسل الشاشة)
        self.services = services
        self.on_click_cb = on_click
        self.on_full_cb = on_full
        self.show_stats = show_stats
        self.shown_count = {}          # cid -> [عدد الصور الملصوقة، من وقت]
        self.names = {}
        self.scale = 1.0
        self._click = None
        self._ignore_click_until = 0.0
        self.views = {}
        self.rects = {}
        self._feeds = {}               # cid -> Event للإيقاف
        self.shown = set()             # اللي وصلتها أول صورة (قبلها تبقى صورة الصفحة)
        self._lock = threading.Lock()
        self._closed = False
        backend.owner = self

    # ---------- من الصفحة ----------
    def set_rects(self, items, scale):
        """items: [{cid, key, x, y, w, h}] بوحدات الصفحة؛ scale: devicePixelRatio."""
        want = {}
        for it in items or []:
            try:
                cid = str(it["cid"])[:10]
                r = tuple(int(round(float(it[k]) * scale)) for k in ("x", "y", "w", "h"))
                rad = int(round(min(max(float(it.get("r") or 0), 0.0), 80.0) * scale))
            except (KeyError, TypeError, ValueError):
                continue
            if r[2] >= 16 and r[3] >= 16:
                want[cid] = (r, str(it.get("key") or cid)[:40], rad)
                self.names[cid] = str(it.get("name") or "")[:40]
        with self._lock:
            if self._closed:
                return
            self.scale = scale
            for cid in list(self.rects):
                if cid not in want:
                    self._stop(cid)
            for cid, (r, key, rad) in want.items():
                svc = self.services(cid)
                if not svc or not svc.live:
                    self._stop(cid)
                    continue
                self.views.setdefault(key, View())
                old = self.rects.get(cid)
                self.rects[cid] = (r, key)
                round_changed = self.radius.get(cid, 0) != rad
                self.radius[cid] = rad
                if cid in self.shown and (not old or old[0] != r or round_changed):
                    self.backend.place(cid, r)
                if cid not in self._feeds:
                    stop = threading.Event()
                    self._feeds[cid] = stop
                    threading.Thread(target=self._feed, args=(cid, svc, stop), daemon=True,
                                     name="native-video").start()

    def _stop(self, cid):
        self.rects.pop(cid, None)
        if cid in self.shown:
            self.shown.discard(cid)
            self.backend.hide(cid)
        stop = self._feeds.pop(cid, None)
        if stop:
            stop.set()

    def close(self):
        with self._lock:
            self._closed = True
            for cid in list(self.rects) + list(self._feeds):
                self._stop(cid)
        self.backend.close()

    # ---------- التغذية ----------
    def _feed(self, cid, svc, stop):
        """مشاهد للبث مثل صفحة MJPEG بالضبط: البث يشتغل بس وفيه مشاهد."""
        svc._viewer(+1)
        seen = svc._latest_no
        try:
            while not stop.is_set() and svc.live:
                got = svc.wait_frame(seen, 0.5)
                if got and not stop.is_set():
                    seen, jpeg = got
                    self.backend.frame(cid, jpeg)
                    with self._lock:
                        if cid not in self.shown and cid in self.rects and not stop.is_set():
                            self.shown.add(cid)
                            self.backend.place(cid, self.rects[cid][0])
        except Exception:
            pass
        finally:
            svc._viewer(-1)
            with self._lock:
                if self._feeds.get(cid) is stop:      # البث خلص من نفسه
                    self._feeds.pop(cid)
                    self.rects.pop(cid, None)
                    if cid in self.shown:
                        self.shown.discard(cid)
                        self.backend.hide(cid)

    # ---------- من مساحة الرسم (خيط الواجهة) ----------
    def view(self, cid):
        r = self.rects.get(cid)
        return self.views.setdefault(r[1] if r else cid, View())

    def on_wheel(self, cid, steps, px, py):
        self.view(cid).wheel(steps, px, py)

    def on_drag(self, cid, dx, dy):
        self.view(cid).drag(dx, dy)

    def on_reset(self, cid):
        self.view(cid).reset()

    def on_double(self, cid):
        if self._click:
            self._click.cancel()
            self._click = None
        self._ignore_click_until = time.monotonic() + CLICK_DELAY + 0.2
        if self.on_full_cb:
            self.on_full_cb(cid)

    def on_click(self, cid):
        if time.monotonic() < self._ignore_click_until:
            return                                   # ثاني ضغطة من الضغطتين
        if self._click:
            self._click.cancel()
        self._click = threading.Timer(CLICK_DELAY, self.on_click_cb, args=(cid,))
        self._click.daemon = True
        self._click.start()

    def label(self, cid):
        return tr(self.names.get(cid, ""))

    def live_badge(self, cid=None):
        """(النص، لون ARGB) لشارة البث: «تسجيل» مع المدة إذا تسجّل، وإلا حسب الثيم."""
        try:
            since = self.rec_since(cid) if cid is not None else None
            if since:
                sec = max(0, int(self.clock() - since))
                h, m = divmod(sec // 60, 60)
                t = f"{h}:{m:02d}:{sec % 60:02d}" if h else f"{m:02d}:{sec % 60:02d}"
                return tr(f"● تسجيل {t}"), REC_COLOR
            text, color = BADGES.get(self.theme(), DEFAULT_BADGE)
            return tr(text), color
        except Exception:
            return DEFAULT_BADGE

    def menu_items(self, cid):
        """قائمة الزر الأيمن على البث: [(النص، دالة)]."""
        items = []
        if self.on_record_cb:
            rec = False
            try:
                rec = bool(self.rec_since(cid))
            except Exception:
                pass
            items.append(("⏹  إيقاف التسجيل وحفظ الفيديو" if rec else "⏺  بدء التسجيل",
                          lambda: self.on_record_cb(cid)))
        light = None
        try:
            light = self.light_state(cid)
        except Exception:
            pass
        if self.on_light_cb and light:
            items.append(("💡  طفّ النور" if light.get("on") else "💡  شغّل النور",
                          lambda: self.on_light_cb(cid)))
        if self.on_full_cb:
            items.append(("تكبير / تصغير", lambda: self.on_full_cb(cid)))
        items.append(("رجوع للحجم الأصلي", lambda: self.on_reset(cid)))
        return [(tr(t), f) for t, f in items]

    def light_button(self, cid, w, h):
        """زر 💡 فوق البث (تحت يسار): (x, y, المقاس, الحالة) أو None لو الكاميرا ما فيها نور."""
        if not self.on_light_cb:
            return None
        try:
            st = self.light_state(cid)
        except Exception:
            st = None
        if not st:
            return None
        k = max(self.scale, 1.0)
        size, m = 30 * k, 10 * k
        if w < size * 3 or h < size * 3:
            return None
        return m, h - m - size, size, st

    def light_hit(self, cid, w, h, x, y):
        b = self.light_button(cid, w, h)
        return bool(b) and b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[2]

    def light_click(self, cid):
        if self.on_light_cb:
            self.on_light_cb(cid)

    def corner(self, cid):
        return self.radius.get(cid, 0)

    def painted(self, cid):
        """الواجهة لصقت صورة (للعداد)."""
        c = self.shown_count.setdefault(cid, [0, time.monotonic(), None])
        c[0] += 1
        now = time.monotonic()
        if now - c[1] >= 2.0:
            c[2] = c[0] / (now - c[1])
            c[0], c[1] = 0, now

    def stats_text(self, cid):
        """سطر السرعة تحت البث (من الإعدادات)."""
        try:
            if not self.show_stats():
                return ""
            svc = self.services(cid)
            rates = svc and svc.stats.rates
            if not rates:
                return tr("جاري قياس السرعة...")
            cam, conv, ms, behind = rates
            shown = (self.shown_count.get(cid) or [0, 0, None])[2]
            parts = [f"الكاميرا {cam:.0f}", f"المعروض {shown:.0f}" if shown is not None else "المعروض ...",
                     f"التحويل {ms:.0f} ملي", f"متأخر {behind:.1f} ث"]
            return tr(" · ".join(parts))
        except Exception:
            return ""


class Pointer:
    """منطق الماوس المشترك: يفرق بين الضغطة والسحب."""

    def __init__(self):
        self.down = None
        self.moved = False
        self.bulb = False               # الضغطة بدأت على زر النور

    def press(self, x, y):
        self.down, self.moved = (x, y), False

    def move(self, x, y):
        """يرجع (dx, dy) بالبكسل لو سحب، وإلا None."""
        if not self.down:
            return None
        dx, dy = x - self.down[0], y - self.down[1]
        if not self.moved and abs(dx) < DRAG_MIN and abs(dy) < DRAG_MIN:
            return None
        self.moved = True
        self.down = (x, y)
        return dx, dy

    def release(self):
        """يرجع True لو كانت ضغطة."""
        was = self.down is not None and not self.moved
        self.down = None
        return was


# ---------- ويندوز: WinForms فوق WebView2 ----------
class WinFormsBackend:
    """مساحات رسم WinForms فوق WebView2.

    خيط الواجهة في ويندوز هو نفسه اللي يحرّك النوافذ، فما نخليه يفك أو يكبّر صور:
    خيط الرسم يجهز صورة بحجم المربع بالضبط (مع الزوم والاسم)، والواجهة بس تلصقها.
    ووقت تحريك أو تكبير أي نافذة نوقف التحديث كامل لين تخلص."""

    def __init__(self, form):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System
        from System.IO import MemoryStream
        from System.Windows import Forms
        from System import Drawing
        from System.Drawing import Drawing2D, Imaging
        from System.Drawing.Text import TextRenderingHint
        self.S, self.F, self.D, self.D2, self.I = System, Forms, Drawing, Drawing2D, Imaging
        self.TRH = TextRenderingHint
        self.MemoryStream = MemoryStream
        from System.Runtime.InteropServices import Marshal
        self.Marshal = Marshal
        self._fast_copy = True
        self.form = form
        self.owner = None
        self.boxes = {}          # cid -> PictureBox (خيط الواجهة)
        self.rounds = {}         # cid -> (w, h, r) آخر زوايا مطبقة
        self.shown_bmp = {}      # cid -> الصورة الملصوقة الحين (خيط الواجهة)
        self.raw = {}            # cid -> آخر صورة من الكاميرا (خيط الرسم)
        self.sizes = {}          # cid -> (w, h)
        self.ready = {}          # cid -> صورة جاهزة ما انلصقت (نسقط الأقدم)
        self.dirty = set()
        self.font, self.font_k = None, None
        self.paused = 0          # نوافذ قيد التحريك
        self.cond = threading.Condition()
        self.closed = False
        threading.Thread(target=self._worker, daemon=True, name="native-draw").start()
        self.watch(form)

    # ---------- إيقاف وقت التحريك ----------
    def watch(self, form):
        """ResizeBegin/End تجي مع التحريك والتكبير بالماوس."""
        try:
            form.ResizeBegin += lambda s, e: self.pause(True)
            form.ResizeEnd += lambda s, e: self.pause(False)
        except Exception:
            pass

    def pause(self, on):
        with self.cond:
            self.paused = max(0, self.paused + (1 if on else -1))
            if not self.paused:
                self.dirty.update(self.raw)        # نرسم آخر صورة بعد التحريك
                self.cond.notify()

    def _ui(self, fn):
        try:
            if not self.form.IsDisposed:
                self.form.BeginInvoke(self.S.Action(fn))
        except Exception:
            pass

    # ---------- من NativeVideo ----------
    def place(self, cid, rect):
        x, y, w, h = rect
        with self.cond:
            changed = self.sizes.get(cid) != (w, h)
            self.sizes[cid] = (w, h)
            if changed and cid in self.raw:
                self.dirty.add(cid)
                self.cond.notify()
        self._ui(lambda: self._place(cid, rect))

    def hide(self, cid):
        with self.cond:
            self.sizes.pop(cid, None)
            self.dirty.discard(cid)
            for d in (self.raw, self.ready):
                old = d.pop(cid, None)
                if old is not None:
                    old.Dispose()
        self._ui(lambda: self._hide(cid))

    def frame(self, cid, jpeg):
        """خيط التغذية: نفك الصورة هنا. نسخة لأن GDI+ يحتاج الـ stream مفتوح طول عمر الأصل."""
        try:
            stream = self.MemoryStream(self._net_bytes(jpeg))
            tmp = self.D.Bitmap(stream)
            img = self.D.Bitmap(tmp)
            tmp.Dispose()
            stream.Dispose()
        except Exception:
            return
        with self.cond:
            if cid not in self.sizes:
                img.Dispose()
                return
            old = self.raw.get(cid)
            self.raw[cid] = img
            self.dirty.add(cid)
            self.cond.notify()
        if old is not None:
            old.Dispose()

    def _net_bytes(self, data):
        """bytes → System.Byte[] بنسخة وحدة (memcpy). التحويل العادي في pythonnet يمر
        بايت بايت، وهذا ثقيل مع كذا كاميرا ويزاحم خيط الواجهة."""
        import ctypes
        if self._fast_copy:
            try:
                import clr
                n = len(data)
                buf = ctypes.create_string_buffer(data, n)
                arr = self.S.Array.CreateInstance(clr.GetClrType(self.S.Byte), n)
                self.Marshal.Copy(self.S.IntPtr.op_Explicit(self.S.Int64(ctypes.addressof(buf))), arr, 0, n)
                return arr
            except Exception:
                self._fast_copy = False            # ما زبطت في هالنسخة: الطريقة العادية
        return self.S.Array[self.S.Byte](data)

    def redraw(self, cid):
        """زوم أو سحب: نرسم آخر صورة من جديد."""
        with self.cond:
            if cid in self.raw:
                self.dirty.add(cid)
                self.cond.notify()

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify()
        for cid in list(self.sizes):
            self.hide(cid)

    # ---------- خيط الرسم ----------
    def _worker(self):
        while True:
            with self.cond:
                while not self.closed and (self.paused or not self.dirty):
                    self.cond.wait()
                if self.closed:
                    return
                cid = self.dirty.pop()
                raw, size = self.raw.get(cid), self.sizes.get(cid)
                if raw is None or not size:
                    continue
                try:
                    out = self._render(cid, raw, size)        # تحت القفل: raw ما ينحذف أثناء الرسم
                except Exception:
                    continue
                old = self.ready.get(cid)
                self.ready[cid] = out
                post = old is None
            if old is not None:
                old.Dispose()                                 # ما انلصقت: الأحدث مكانها
            if post:
                self._ui(lambda c=cid: self._show(c))

    def _render(self, cid, raw, size):
        D = self.D
        w, h = size
        out = D.Bitmap(w, h, self.I.PixelFormat.Format32bppPArgb)   # أسرع شكل للصق
        g = D.Graphics.FromImage(out)
        try:
            g.Clear(D.Color.Black)
            g.InterpolationMode = self.D2.InterpolationMode.Bilinear
            g.PixelOffsetMode = self.D2.PixelOffsetMode.HighSpeed
            (dx, dy, dw, dh), (sx, sy, sw, sh) = fit(raw.Width, raw.Height, w, h, self.owner.view(cid))
            g.DrawImage(raw, D.RectangleF(dx, dy, dw, dh), D.RectangleF(sx, sy, sw, sh),
                        D.GraphicsUnit.Pixel)
            try:
                self._labels(cid, w, g)
                self._stats_line(cid, w, h, g)
                self._bulb(cid, w, h, g)
            except Exception:
                pass
        finally:
            g.Dispose()
        return out

    def _stats_line(self, cid, w, h, g):
        text = self.owner.stats_text(cid)
        if not text:
            return
        D = self.D
        k = max(self.owner.scale, 1.0)
        rtl = D.StringFormat() if ltr() else D.StringFormat(D.StringFormatFlags.DirectionRightToLeft)
        sz = g.MeasureString(text, self.font, 10000, rtl)
        pad, m = 6 * k, 8 * k
        x, y = w - m - sz.Width - 2 * pad, h - m - sz.Height - pad
        self._pill(g, x, y, sz.Width + 2 * pad, sz.Height + pad, D.Color.FromArgb(190, 0, 0, 0))
        g.DrawString(text, self.font, D.Brushes.White, D.RectangleF(x + pad, y + pad / 2, sz.Width + 1, sz.Height), rtl)
        rtl.Dispose()

    def _labels(self, cid, width, g):
        """اسم الكاميرا فوق يمين، وشارة «مباشر» فوق يسار (مثل الصفحة)."""
        D = self.D
        k = max(self.owner.scale, 1.0)
        if self.font is None or self.font_k != k:
            self.font = D.Font("Segoe UI", 10.0 * k, D.FontStyle.Bold, D.GraphicsUnit.Pixel)
            self.font_k = k
        g.TextRenderingHint = self.TRH.AntiAliasGridFit
        g.SmoothingMode = self.D2.SmoothingMode.AntiAlias
        pad, m = 8 * k, 10 * k
        rtl = D.StringFormat() if ltr() else D.StringFormat(D.StringFormatFlags.DirectionRightToLeft)
        name = self.owner.label(cid)
        if name:
            sz = g.MeasureString(name, self.font, 10000, rtl)
            x = m if ltr() else width - m - sz.Width - 2 * pad
            self._pill(g, x, m, sz.Width + 2 * pad, sz.Height + pad, D.Color.FromArgb(150, 0, 0, 0))
            g.DrawString(name, self.font, D.Brushes.White,
                         D.RectangleF(x + pad, m + pad / 2, sz.Width + 1, sz.Height), rtl)
        text, argb = self.owner.live_badge(cid)
        sz = g.MeasureString(text, self.font, 10000, rtl)
        bx = width - m - sz.Width - 2 * pad if ltr() else m
        self._pill(g, bx, m, sz.Width + 2 * pad, sz.Height + pad, D.Color.FromArgb(*argb))
        g.DrawString(text, self.font, D.Brushes.White,
                     D.RectangleF(bx + pad, m + pad / 2, sz.Width + 1, sz.Height), rtl)
        rtl.Dispose()

    def _bulb(self, cid, w, h, g):
        b = self.owner.light_button(cid, w, h)
        if not b:
            return
        D = self.D
        x, y, s, st = b
        on, busy, err = st.get("on") is True, st.get("busy"), bool(st.get("error"))
        bg = D.Color.FromArgb(235, 245, 197, 66) if on else D.Color.FromArgb(170, 5, 8, 15)
        fg = D.Color.FromArgb(255, 42, 29, 0) if on else (
            D.Color.FromArgb(255, 255, 138, 128) if err else D.Color.FromArgb(255, 223, 231, 245))
        if busy:
            bg = D.Color.FromArgb(110, bg.R, bg.G, bg.B)
        g.SmoothingMode = self.D2.SmoothingMode.AntiAlias
        brush = D.SolidBrush(bg)
        g.FillEllipse(brush, D.RectangleF(x, y, s, s))
        brush.Dispose()
        pen = D.Pen(fg, max(1.6, s * 0.07))
        r = s * 0.2                              # المصباح: دائرة فوق وقاعدة تحت
        cx, cy = x + s / 2, y + s * 0.42
        g.DrawEllipse(pen, D.RectangleF(cx - r, cy - r, 2 * r, 2 * r))
        g.DrawLine(pen, cx - r * 0.55, y + s * 0.70, cx + r * 0.55, y + s * 0.70)
        g.DrawLine(pen, cx - r * 0.35, y + s * 0.80, cx + r * 0.35, y + s * 0.80)
        pen.Dispose()

    def _pill(self, g, x, y, w, h, color):
        path = self.D2.GraphicsPath()
        d = h
        path.AddArc(self.D.RectangleF(x, y, d, d), 90, 180)
        path.AddArc(self.D.RectangleF(x + w - d, y, d, d), 270, 180)
        path.CloseFigure()
        brush = self.D.SolidBrush(color)
        g.FillPath(brush, path)
        brush.Dispose()
        path.Dispose()

    # ---------- خيط الواجهة ----------
    def _place(self, cid, rect):
        box = self.boxes.get(cid)
        if box is None:
            box = self.F.PictureBox()            # مزدوج التخزين جاهز: ما يرمش
            box.BackColor = self.D.Color.Black
            box.Cursor = self.F.Cursors.Hand
            ptr = Pointer()
            box.Paint += lambda s, e, c=cid: self._paint(c, e)
            box.MouseWheel += lambda s, e, c=cid: self._wheel(c, s, e)
            box.MouseDown += lambda s, e, c=cid: self._down(c, ptr, e)
            box.MouseMove += lambda s, e, c=cid: self._move(c, ptr, s, e)
            box.MouseUp += lambda s, e, c=cid: self._up(c, ptr, e)
            box.MouseDoubleClick += lambda s, e, c=cid: self._double(c, e)
            self.form.Controls.Add(box)
            self.boxes[cid] = box
        x, y, w, h = rect
        box.SetBounds(x, y, w, h)
        try:
            self._round(cid, box, w, h, self.owner.corner(cid))
        except Exception:                       # الزوايا شكل بس: ما توقف البث
            pass
        box.Visible = True
        box.BringToFront()
        box.Invalidate()

    def _round(self, cid, box, w, h, r):
        """زوايا البث تتبع إطار الثيم (المربع نفسه مستطيل في ويندوز)."""
        key = (w, h, r)
        if self.rounds.get(cid) == key:
            return
        self.rounds[cid] = key
        old = box.Region
        if r <= 0:
            box.Region = None
        else:
            path = self.D2.GraphicsPath()
            d = min(2 * r, w, h)
            path.AddArc(0, 0, d, d, 180, 90)
            path.AddArc(w - d, 0, d, d, 270, 90)
            path.AddArc(w - d, h - d, d, d, 0, 90)
            path.AddArc(0, h - d, d, d, 90, 90)
            path.CloseFigure()
            box.Region = self.D.Region(path)
            path.Dispose()
        if old is not None:
            old.Dispose()

    def _hide(self, cid):
        self.rounds.pop(cid, None)
        box = self.boxes.pop(cid, None)
        if box is not None:
            self.form.Controls.Remove(box)
            box.Dispose()
        bmp = self.shown_bmp.pop(cid, None)
        if bmp is not None:
            bmp.Dispose()

    def _show(self, cid):
        with self.cond:
            img = self.ready.pop(cid, None)
        if img is None:
            return
        box = self.boxes.get(cid)
        if box is None:
            img.Dispose()
            return
        old = self.shown_bmp.get(cid)
        self.shown_bmp[cid] = img
        if old is not None:
            old.Dispose()
        box.Invalidate()
        self.owner.painted(cid)

    def _paint(self, cid, e):
        bmp = self.shown_bmp.get(cid)
        if bmp is not None:
            e.Graphics.DrawImageUnscaled(bmp, 0, 0)        # جاهزة بحجم المربع: لصق بس

    def _left(self, e):
        return e.Button == self.F.MouseButtons.Left

    def _wheel(self, cid, box, e):
        w, h = max(box.Width, 1), max(box.Height, 1)
        self.owner.on_wheel(cid, e.Delta / 120.0, e.X / w, e.Y / h)
        self.redraw(cid)

    def _down(self, cid, ptr, e):
        box = self.boxes.get(cid)
        if self._left(e) and box is not None and \
                self.owner.light_hit(cid, box.Width, box.Height, e.X, e.Y):
            ptr.bulb = True                      # ضغطة على زر النور: مو على البث
            return
        if self._left(e):
            ptr.press(e.X, e.Y)
        elif e.Button == self.F.MouseButtons.Right:     # الأيمن: قائمة (تسجيل، تكبير، الحجم الأصلي)
            self._context(cid, e)

    def _context(self, cid, e):
        box = self.boxes.get(cid)
        if box is None:
            return
        menu = getattr(self, "_menu", None)
        if menu is None:
            menu = self._menu = self.F.ContextMenuStrip()
            menu.ShowImageMargin = False
        menu.RightToLeft = self.F.RightToLeft.No if ltr() else self.F.RightToLeft.Yes
        menu.Items.Clear()
        for text, fn in self.owner.menu_items(cid):
            item = menu.Items.Add(text)
            item.Click += (lambda s, a, f=fn, c=cid: (f(), self.redraw(c)))
        menu.Show(box, e.Location)

    def _double(self, cid, e):
        box = self.boxes.get(cid)
        if box is not None and self.owner.light_hit(cid, box.Width, box.Height, e.X, e.Y):
            return                               # ضغطتين سريعة على زر النور: مو تكبير
        if self._left(e):
            self.owner.on_double(cid)

    def _move(self, cid, ptr, box, e):
        d = ptr.move(e.X, e.Y)
        if d:
            self.owner.on_drag(cid, d[0] / max(box.Width, 1), d[1] / max(box.Height, 1))
            self.redraw(cid)

    def _up(self, cid, ptr, e):
        if getattr(ptr, "bulb", False):
            ptr.bulb = False
            self.owner.light_click(cid)
            self.redraw(cid)
            return
        if self._left(e) and ptr.release():
            self.owner.on_click(cid)


# ---------- لينكس (للتجربة): Qt فوق QWebEngine ----------
class QtBackend:
    def __init__(self, window):
        from qtpy import QtCore, QtGui, QtWidgets
        self.C, self.G, self.W = QtCore, QtGui, QtWidgets
        self.win = window
        self.owner = None
        self.boxes = {}
        backend = self

        class Box(QtWidgets.QWidget):
            def __init__(self, cid):
                super().__init__(window)
                self.cid, self.img, self.ptr = cid, None, Pointer()
                self.setAutoFillBackground(False)
                self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

            def paintEvent(self, ev):
                p = QtGui.QPainter(self)
                p.fillRect(self.rect(), QtGui.QColor("black"))
                if self.img is not None:
                    (dx, dy, dw, dh), (sx, sy, sw, sh) = fit(
                        self.img.width(), self.img.height(), self.width(), self.height(),
                        backend.owner.view(self.cid))
                    p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
                    p.drawImage(QtCore.QRectF(dx, dy, dw, dh), self.img,
                                QtCore.QRectF(sx, sy, sw, sh))
                self.labels(p)
                p.end()

            def labels(self, p):
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                f = QtGui.QFont()
                f.setPixelSize(13)
                f.setBold(True)
                p.setFont(f)
                fm = QtGui.QFontMetrics(f)
                pad, m, h = 8, 10, fm.height() + 6

                def pill(x, text, color):
                    w = fm.horizontalAdvance(text) + 2 * pad
                    r = QtCore.QRectF(x if x >= 0 else self.width() - m - w, m, w, h)
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(color)
                    p.drawRoundedRect(r, h / 2, h / 2)
                    p.setPen(QtGui.QColor("white"))
                    p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, text)
                name = backend.owner.label(self.cid)
                if name:
                    pill(m if ltr() else -1, name, QtGui.QColor(0, 0, 0, 150))
                text, (a, r_, g_, b_) = backend.owner.live_badge(self.cid)
                pill(-1 if ltr() else m, text, QtGui.QColor(r_, g_, b_, a))
                b = backend.owner.light_button(self.cid, self.width(), self.height())
                if b:
                    x, y, s, st = b
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(QtGui.QColor(245, 197, 66, 235) if st.get("on") is True
                               else QtGui.QColor(5, 8, 15, 170))
                    p.drawEllipse(QtCore.QRectF(x, y, s, s))
                    p.setPen(QtGui.QColor(42, 29, 0) if st.get("on") is True else QtGui.QColor("white"))
                    p.drawText(QtCore.QRectF(x, y, s, s), QtCore.Qt.AlignmentFlag.AlignCenter, "💡")
                info = backend.owner.stats_text(self.cid)
                if info:
                    w = fm.horizontalAdvance(info) + 2 * pad
                    r = QtCore.QRectF(self.width() - m - w, self.height() - m - h, w, h)
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(QtGui.QColor(0, 0, 0, 190))
                    p.drawRoundedRect(r, h / 2, h / 2)
                    p.setPen(QtGui.QColor("white"))
                    p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, info)

            def wheelEvent(self, ev):
                pos = ev.position()
                backend.owner.on_wheel(self.cid, ev.angleDelta().y() / 120.0,
                                       pos.x() / max(self.width(), 1), pos.y() / max(self.height(), 1))
                self.update()

            def mousePressEvent(self, ev):
                if ev.button() == QtCore.Qt.MouseButton.RightButton:
                    menu = QtWidgets.QMenu(self)
                    menu.setLayoutDirection(QtCore.Qt.LayoutDirection.LeftToRight if ltr()
                                            else QtCore.Qt.LayoutDirection.RightToLeft)
                    for text, fn in backend.owner.menu_items(self.cid):
                        menu.addAction(text).triggered.connect(lambda _=False, f=fn: (f(), self.update()))
                    menu.popup(ev.globalPosition().toPoint())
                elif ev.button() == QtCore.Qt.MouseButton.LeftButton:
                    if backend.owner.light_hit(self.cid, self.width(), self.height(),
                                               ev.position().x(), ev.position().y()):
                        self.ptr.bulb = True
                        return
                    self.ptr.press(ev.position().x(), ev.position().y())

            def mouseMoveEvent(self, ev):
                d = self.ptr.move(ev.position().x(), ev.position().y())
                if d:
                    backend.owner.on_drag(self.cid, d[0] / max(self.width(), 1),
                                          d[1] / max(self.height(), 1))
                    self.update()

            def mouseReleaseEvent(self, ev):
                if getattr(self.ptr, "bulb", False):
                    self.ptr.bulb = False
                    backend.owner.light_click(self.cid)
                    self.update()
                    return
                if self.ptr.release():
                    backend.owner.on_click(self.cid)

            def mouseDoubleClickEvent(self, ev):
                if ev.button() == QtCore.Qt.MouseButton.LeftButton and not backend.owner.light_hit(
                        self.cid, self.width(), self.height(), ev.position().x(), ev.position().y()):
                    backend.owner.on_double(self.cid)

        self.Box = Box

        class Bridge(QtCore.QObject):
            call = QtCore.Signal(object)

            def run(self, fn):          # ينفذ في خيط الواجهة
                fn()

        self.bridge = Bridge()
        # ننشئه من خيط ثاني: لازم ينتقل لخيط الواجهة وإلا ما تنفذ الطلبات
        self.bridge.moveToThread(QtWidgets.QApplication.instance().thread())
        self.bridge.call.connect(self.bridge.run, QtCore.Qt.ConnectionType.QueuedConnection)

    def _ui(self, fn):
        self.bridge.call.emit(fn)

    def place(self, cid, rect):
        def go():
            box = self.boxes.get(cid)
            if box is None:
                box = self.boxes[cid] = self.Box(cid)
            box.setGeometry(*rect)
            r = self.owner.corner(cid)
            if r > 0:
                path = self.G.QPainterPath()
                path.addRoundedRect(self.C.QRectF(0, 0, rect[2], rect[3]), r, r)
                box.setMask(self.G.QRegion(path.toFillPolygon().toPolygon()))
            else:
                box.clearMask()
            box.show()
            box.raise_()
            box.update()
        self._ui(go)

    def hide(self, cid):
        def go():
            box = self.boxes.pop(cid, None)
            if box is not None:
                box.hide()
                box.deleteLater()
        self._ui(go)

    def frame(self, cid, jpeg):
        img = self.G.QImage.fromData(jpeg, "JPEG")

        def go():
            box = self.boxes.get(cid)
            if box is not None:
                box.img = img
                box.update()
                self.owner.painted(cid)
        self._ui(go)

    def close(self):
        for cid in list(self.boxes):
            self.hide(cid)


def make_backend(window):
    """يرجع مساحة رسم تناسب واجهة pywebview، أو None (يرجع للعرض داخل الصفحة)."""
    native = getattr(window, "native", None)
    if native is None:
        return None
    try:
        mod = type(native).__module__
        if "winforms" in mod:
            return WinFormsBackend(native)
        if "qt" in mod:
            return QtBackend(native)
    except Exception:
        return None
    return None
