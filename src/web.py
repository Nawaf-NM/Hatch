"""الواجهة: نافذة pywebview (WebView2 في ويندوز) تعرض webui/index.html.

- الصفحة تُحمّل كنص مباشرة (بدون سيرفر http). المنفذ الوحيد: صور الكاميرا على 127.0.0.1.
- الخطوط والأيقونات مضمّنة في الصفحة، فما تطلب أي شي من الإنترنت.
- كل أوامر النافذة تمر عبر خيط واحد (worker) حتى ما يتعطل خيط التطبيق أبداً."""
import base64
import datetime
import json
import os
import queue
import sys
import threading

import i18n

FONTS = [("Regular", 400), ("SemiBold", 600), ("Bold", 700)]
MIN_SIZE = (340, 330)
TITLE = "Hatch"
COMMANDS = {"open", "close", "stop", "quarter", "half"}
JS_TIMEOUT = 5.0     # أقصى انتظار لرد الصفحة (بعدها نكمل الطابور بدونه)

EDGE_ARGS = " ".join([
    "--renderer-process-limit=1", "--disable-extensions", "--disable-background-networking",
    "--disable-component-update", "--disable-sync", "--no-pings", "--disable-breakpad",
    "--disable-features=Translate,msSmartScreenProtection,msEdgeShoppingAssistant,"
    "AutofillServerCommunication,SpareRendererForSitePerProcess",
])


def build_html(resource, page="main"):
    """index.html مع style.css و app.js والخطوط داخل ملف واحد.
    page="settings": نفس الصفحة تعرض نموذج الإعدادات فقط (نافذة الإعدادات المستقلة)."""
    def read(name, mode="r"):
        with open(resource(os.path.join("webui", name)), mode,
                  **({} if "b" in mode else {"encoding": "utf-8"})) as f:
            return f.read()
    faces = []
    for name, weight in FONTS:
        data = base64.b64encode(read(f"fonts/{name}.woff2", "rb")).decode()
        faces.append("@font-face{font-family:'Plex Arabic';font-weight:%d;"
                     "src:url(data:font/woff2;base64,%s) format('woff2');}" % (weight, data))
    own = page in ("log", "toast")          # نافذة السجل ونافذة الإشعار: صفحات خاصة
    html = read(f"{page}.html" if own else "index.html")
    css = read("style.css") + ("\n" + read(f"{page}.css") if own else "")
    html = html.replace("/*STYLE*/", "\n".join(faces) + "\n" + css)
    html = html.replace("<body ", f'<body data-page="{page}" ', 1)
    langs = json.dumps(i18n.page_data(resource), ensure_ascii=False).replace("</", "<\\/")
    return html.replace("/*SCRIPT*/", "window.I18N = %s;\n%s\n%s" % (
        langs, read("i18n.js"), read(f"{page}.js" if own else "app.js")))



# ---------- مكان النافذة ببكسل الشاشة (ويندوز) ----------
def win_rect(hwnd):
    """(x, y) الفعلي من ويندوز، أو None (مصغّرة، أو مو ويندوز)."""
    if not hwnd or sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        if u.IsIconic(hwnd) or not u.IsWindowVisible(hwnd):
            return None
        r = wintypes.RECT()
        if not u.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top
    except Exception:
        return None


def win_move(hwnd, x, y):
    """ينقل النافذة لـ(x, y) الفعلي إذا المكان داخل شاشة موجودة."""
    if not hwnd or sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.MonitorFromPoint.restype = wintypes.HMONITOR
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        if not u.MonitorFromPoint(wintypes.POINT(x + 120, y + 15), 0):   # برا كل الشاشات
            return False
        # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
        return bool(u.SetWindowPos(hwnd, None, int(x), int(y), 0, 0, 0x0001 | 0x0004 | 0x0010))
    except Exception:
        return False

class Api:
    """ما تقدر الصفحة تستدعيه (window.pywebview.api). كل شي يمر عبر طابور التطبيق.
    الأسماء التي تبدأ بـ _ لا تظهر للصفحة."""

    def __init__(self, app, view=None, page="main"):
        self._app = app
        self._view = view
        self._page = page

    def ready(self):
        return self._app.call(self._app.snapshot)

    def backup(self, kind):
        """حفظ نسخة من الإعدادات في ملف، أو استرجاعها (نافذة الإعدادات)."""
        import webview
        import backup
        win = (self._view.settings_window if self._page == "settings" else None) or self._view.window
        types = (i18n.tr("نسخة Hatch (*.zip;*.json)"), "All files (*.*)")
        if kind == "export":
            name = "hatch-backup-%s.zip" % datetime.date.today().isoformat()
            path = win.create_file_dialog(webview.FileDialog.SAVE, save_filename=name, file_types=types)
            if not path:
                return {"ok": None}
            path = path[0] if isinstance(path, (list, tuple)) else path
            data = self._app.call(self._app.export_backup)
            try:
                if path.lower().endswith(".json"):          # الإعدادات بس (مثل قبل)
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                    return {"ok": True, "text": f"انحفظت النسخة في {path}"}
                if not path.lower().endswith(".zip"):
                    path += ".zip"
                counts = backup.write_zip(path, data, self._app.log)
            except OSError as e:
                return {"ok": False, "error": f"ما قدرت أحفظ الملف: {e}"}
            return {"ok": True, "text": f"انحفظت النسخة في {path}\n"
                                        f"الإعدادات + {counts['entries']} عملية + {counts['snaps']} لقطة"}
        if kind == "import":
            paths = win.create_file_dialog(webview.FileDialog.OPEN, file_types=types)
            if not paths:
                return {"ok": None}
            path = paths[0] if isinstance(paths, (list, tuple)) else paths
            try:
                data, extras = backup.read(path)
            except (OSError, ValueError) as e:
                return {"ok": False, "error": f"ما قدرت أقرأ الملف: {e}"}
            result = self._app.call(self._app.import_backup, data, timeout=20)
            if result.get("ok") and extras:
                added = backup.restore_extras(path, self._app.log)
                result["text"] = (result.get("text") or "انسترجعت الإعدادات") + \
                    f"\n+ {added['entries']} عملية و{added['snaps']} لقطة"
            return result
        return {"ok": None}

    def open_settings(self):
        # مباشرة لطابور النافذة: ما ننتظر خلف أوامر البرنامج (اتصال بطيء مثلاً)
        self._view.open_settings()

    def close_settings(self):
        self._view.close_settings()

    def open_recordings(self):
        self._app.post(self._app.open_recordings)

    def light_check(self, cid):
        self._app.post(self._app.light_diagnose, str(cid)[:10])

    def command(self, cmd, box=None):
        if cmd not in COMMANDS:
            return
        if box is not None:
            self._app.post(self._app.set_box, box)
        self._app.dispatch(cmd, "ui")

    def preset(self, percent):
        if int(percent) in (25, 50, 75):
            self._app.post(self._app.preset, int(percent))

    def set_box(self, text):
        self._app.post(self._app.set_box, str(text)[:10])

    def login(self, email, password):
        self._app.post(self._app.submit_login, email, password)

    def cancel_login(self):
        self._app.post(self._app.cancel_login)

    def forget(self):
        self._app.post(self._app.forget)

    def get_settings(self):
        return self._app.call(self._app.get_settings)

    def save_settings(self, form):
        return self._app.call(self._app.save_settings, form)

    def calibration(self, action):
        fn = {"open": self._app.open_calibration, "start": self._app.start_calibration,
              "finish": self._app.finish_calibration,
              "close": self._app.close_calibration}.get(action)
        if fn:
            self._app.post(fn)

    def alert(self, choice):
        self._app.post(self._app.alert_choice, choice)

    def open_log(self):
        self._app.post(self._app.open_log)

    def open_log_file(self):
        self._app.post(self._app.open_log_file)

    def log_data(self, version=None):
        return self._app.call(self._app.log_data, version, timeout=10)

    def toast_data(self):
        return self._app.call(self._app.toast_data)

    def toast_choice(self, toast_id, choice):
        self._app.post(self._app.toast_choice, toast_id, str(choice))

    def set_away(self, on):
        self._app.post(self._app.set_away, bool(on))

    def open_clip(self, name):
        self._app.post(self._app.open_clip, name)

    def log_image(self, name):
        """لقطة من السجل كـ data URL، أو None (ما انحفظت أو انحذفت)."""
        import camhub
        path = camhub.snap_path(name)
        if not path:
            return None
        try:
            if os.path.getsize(path) > 3_000_000:
                return None
            with open(path, "rb") as f:
                return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
        except OSError:
            return None

    def log_export(self):
        """نافذة السجل: حفظ كل العمليات CSV."""
        import webview
        win = self._view.log_window or self._view.window
        path = win.create_file_dialog(webview.FileDialog.SAVE, save_filename="hatch-log.csv",
                                      file_types=(i18n.tr("جدول CSV (*.csv)"), "All files (*.*)"))
        if not path:
            return {"ok": None}
        path = path[0] if isinstance(path, (list, tuple)) else path
        try:
            text = self._app.log.csv_text(i18n.tr)
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(text)
        except OSError as e:
            return {"ok": False, "error": f"ما قدرت أحفظ الملف: {e}"}
        return {"ok": True, "text": f"انحفظ السجل في {path}"}

    def set_mode(self, mode):
        self._app.post(self._app.set_mode, mode)

    def layout(self, mode):
        if self._page != "main":            # حجم نافذة الإعدادات ما له دخل بشكل البرنامج
            return
        self._app.post(self._app.layout_changed, mode)

    def hide(self):
        self._app.post(self._app.hide)

    def camera(self, action, cid=None):
        """cid: كاميرا معيّنة (وضع الكاميرات)، وإلا الظاهرة."""
        cid = None if cid is None else str(cid)[:10]
        if action in ("live", "still", "refresh", "login", "record", "light"):
            self._app.post(self._app.camera_action, action, cid)
        elif action == "select" and cid is not None:
            self._app.post(self._app.camera_action, "select", cid)

    def video_rects(self, items, scale=1):
        """أماكن مربعات البث المباشر (نافذة البرنامج بس)."""
        nv = self._view and self._view.nv
        if nv is None or self._page != "main" or not isinstance(items, list):
            return
        try:
            scale = min(max(float(scale), 0.5), 4.0)
        except (TypeError, ValueError):
            scale = 1.0
        nv.set_rects(items[:16], scale)

    def camera_login(self, user, password):
        self._app.post(self._app.submit_camera_login, str(user), str(password))

    def cancel_camera_login(self):
        self._app.post(self._app.cancel_camera_login)


class WebView:
    def __init__(self, resource):
        self.resource = resource
        self.ops = queue.Queue()
        self.window = None
        self.settings_window = None
        self.log_window = None
        self.toast_window = None
        self._latest = None
        self._lock = threading.Lock()
        self.nv = None                      # البث برسم مباشر (None = داخل الصفحة)

    # ---------- من خيط التطبيق ----------
    def attach(self, app, hidden=False):
        import webview
        self.webview = webview
        self.app = app
        w, h, x, y = app.place(app.settings["view_mode"])
        if x is not None:
            x, y = self.safe_position(x, y, w, h)    # مكان قديم برا الشاشة: نرجعها للنص
        self.window = webview.create_window(
            i18n.tr(TITLE), html=build_html(self.resource), js_api=Api(app, self),
            width=w, height=h, x=x, y=y, min_size=MIN_SIZE, hidden=hidden,
            background_color="#0d1424", text_select=False)
        ev = self.window.events
        ev.closing += self._on_closing
        ev.minimized += self._on_minimized
        ev.resized += self._on_resized
        ev.moved += self._on_moved
        ev.shown += self._on_shown
        self._px_done = False
        threading.Thread(target=self._worker, daemon=True, name="webview-ops").start()

    def render(self, snapshot):
        with self._lock:
            pending = self._latest is not None
            self._latest = snapshot           # نرسل آخر حالة فقط
        if not pending:
            self.ops.put(("render",))

    def message(self, kind, title, text):
        self._js("ui.message(%s)" % json.dumps({"kind": kind, "title": title, "text": text},
                                               ensure_ascii=False))

    def show(self, attention=False):
        self.ops.put(("show", attention))

    def hide(self):
        self.ops.put(("hide",))

    def set_language(self):
        """تغيّرت اللغة: عنوان النوافذ (والصفحة تتبع الحالة)."""
        self.ops.put(("title",))

    def apply_mode(self, mode, w, h, x, y):
        self.ops.put(("mode", mode, w, h, x, y))

    def destroy(self):
        self.ops.put(("destroy",))

    def open_settings(self):
        self.ops.put(("settings",))

    def close_settings(self):
        self.ops.put(("settings_close",))

    def open_log(self):
        self.ops.put(("log",))

    def toast(self, info):
        self.ops.put(("toast", info))

    def close_toast(self):
        self.ops.put(("toast_close",))

    def run(self):
        import sys
        gui = "edgechromium" if sys.platform == "win32" else None
        if sys.platform == "win32":
            # محرك Edge أخف: عملية عرض وحدة للنافذتين، وبدون الإضافات والتحديثات والخدمات
            # اللي تشتغل بالخلفية (الصفحة ما تحتاج إنترنت أصلاً)
            os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", EDGE_ARGS)
        icon = self.resource("hatch.ico")
        self.webview.start(gui=gui, debug=False, private_mode=True,
                           icon=icon if os.path.exists(icon) else None)

    def _watch_moves(self, win):
        """تحريك نافذة الإعدادات يوقف رسم البث لحظياً (نفس خيط الواجهة في ويندوز)."""
        try:
            backend = self.nv and self.nv.backend
            if backend is not None and hasattr(backend, "watch") and win.native is not None:
                backend.watch(win.native)
        except Exception:
            pass

    def _settings_closed(self):
        self.settings_window = None

    def _log_closed(self):
        self.log_window = None

    def _toast_closed(self):
        self.toast_window = None

    def _close_toast(self):
        tw, self.toast_window = self.toast_window, None
        if tw is not None:
            try:
                tw.destroy()
            except Exception:
                pass

    def _alive(self, win):
        """النافذة لسا موجودة؟ (لو حدث الإغلاق ما وصل، ما نعلق عليها للأبد)."""
        try:
            if win.events.closed.is_set():
                return False
            return win in list(self.webview.windows)
        except Exception:
            return False

    def _run_js(self, win, script):
        """ينفذ سكربت في الصفحة بدون ما يعلّق طابور النافذة.

        pywebview ينتظر رد الصفحة بدون حد؛ لو ما رجع رد (الصفحة مشغولة أو خطأ داخلي)
        يوقف كل شي بعده، ومنها فتح الإعدادات. في ويندوز نرسله بدون انتظار، وغيره بحد أقصى."""
        if self._exec_async(win, script):
            return
        done = threading.Event()

        def go():
            try:
                win.run_js(script)
            except Exception:
                pass
            finally:
                done.set()
        threading.Thread(target=go, daemon=True, name="run-js").start()
        done.wait(JS_TIMEOUT)

    def _exec_async(self, win, script):
        if sys.platform != "win32":
            return False
        try:
            from webview.platforms.winforms import BrowserView
            from System import Action
            form = BrowserView.instances.get(win.uid)
            wv = form.browser.webview

            def go():                       # خيط الواجهة (خصائص WebView2 ما تنقرأ من غيره)
                try:
                    if wv.CoreWebView2 is not None:
                        wv.ExecuteScriptAsync(script)
                except Exception:
                    pass
            form.BeginInvoke(Action(go))
            return True
        except Exception:
            return False

    def _screen_height(self):
        try:
            return int(self.webview.screens[0].height)
        except Exception:
            return 1080

    def safe_position(self, x, y, w, h):
        """مكان النافذة لازم يكون ظاهر في شاشة من الشاشات (شريط العنوان على الأقل).
        وإلا نحطها في نص الشاشة الرئيسية. هذا يمنع اختفاء النافذة برا الشاشة."""
        try:
            screens = list(self.webview.screens)
        except Exception:
            screens = []
        if not screens:
            return x, y
        if x is not None and y is not None:
            for sc in screens:
                left, top = sc.x, sc.y
                right, bottom = sc.x + sc.width, sc.y + sc.height
                # 120 بكسل من شريط العنوان داخل الشاشة تكفي عشان تقدر تسحبها
                if left - w + 120 <= x <= right - 120 and top <= y <= bottom - 60:
                    # نرجّعها كاملة داخل نفس الشاشة إذا الحجم الجديد طلّعها
                    x = max(left, min(x, right - w))
                    y = max(top, min(y, bottom - h - 40))
                    return int(x), int(y)
        sc = screens[0]
        return int(sc.x + max(0, (sc.width - w) // 2)), int(sc.y + max(0, (sc.height - h) // 2))

    # ---------- أحداث النافذة ----------
    def _tray_only(self):
        """البرنامج جنب الساعة بس، ما له زر في شريط المهام.
        ShowInTaskbar في WinForms يعيد إنشاء النافذة (وممكن يخرب WebView2)، فنسويها
        بالطريقة المعروفة في ويندوز: نافذة مالكة مخفية + نشيل WS_EX_APPWINDOW."""
        if sys.platform != "win32" or not getattr(self.app, "tray", None):
            return
        form = getattr(self.window, "native", None)
        if form is None or not hasattr(form, "BeginInvoke"):
            return
        import ctypes
        from ctypes import wintypes
        from System import Action
        u = ctypes.windll.user32
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        get = u.GetWindowLongPtrW
        get.restype, get.argtypes = ctypes.c_ssize_t, [wintypes.HWND, ctypes.c_int]
        put = u.SetWindowLongPtrW
        put.restype, put.argtypes = ctypes.c_ssize_t, [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        GWL_EXSTYLE, GWLP_HWNDPARENT, WS_EX_APPWINDOW = -20, -8, 0x00040000

        def go():
            try:
                hwnd = wintypes.HWND(form.Handle.ToInt64())
                owner = u.CreateWindowExW(0, "STATIC", "hatch-owner", 0, 0, 0, 0, 0,
                                          None, None, None, None)
                if not owner:
                    return
                self._owner = owner                       # يبقى طول عمر البرنامج (خيط الواجهة)
                was_visible = form.Visible
                if was_visible:
                    form.Hide()
                put(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) & ~WS_EX_APPWINDOW)
                put(hwnd, GWLP_HWNDPARENT, owner)
                if was_visible:
                    form.Show()
            except Exception:
                pass
        try:
            form.BeginInvoke(Action(go))
        except Exception:
            pass

    def _on_minimized(self):
        # ما لها مكان في شريط المهام: التصغير يخفيها لأيقونة الساعة
        if sys.platform == "win32" and getattr(self.app, "tray", None):
            self.app.post(self.app.hide)

    def _on_closing(self):
        if self.app.closing:
            return True
        self.app.post(self.app.hide)          # X = إخفاء في شريط المهام
        return False

    def _on_resized(self, w, h):
        if w >= MIN_SIZE[0] - 20 and h >= MIN_SIZE[1] - 20:      # مو مصغّرة في الشريط
            self.app.post(self.app.window_resized, w, h)

    def _on_moved(self, x, y):
        if x is not None and x > -10000:                          # مو مصغّرة في الشريط
            self.app.post(self.app.window_moved, x, y)
            if self._px_done:
                px = win_rect(self._hwnd())
                if px:
                    self.app.post(self.app.window_moved_px, *px)

    def _on_shown(self):
        if not self._px_done:
            self._px_done = True
            self._restore_px()

    def _hwnd(self):
        try:
            return int(self.window.native.Handle.ToInt64())
        except Exception:
            return None

    def _restore_px(self, mode=None):
        """أول ظهور وبعد تبديل الوضع: نفس المكان المحفوظ ببكسل الشاشة."""
        try:
            px = self.app.window_px(mode)
        except Exception:
            px = None
        if px:
            win_move(self._hwnd(), *px)

    # ---------- خيط النافذة ----------
    def _js(self, script):
        self.ops.put(("js", script))

    def _start_native_video(self):
        if os.environ.get("HATCH_PAGE_VIDEO"):      # للمقارنة: البث داخل الصفحة
            return
        try:
            from nativevideo import NativeVideo, make_backend
            backend = make_backend(self.window)
            if backend is None:
                return
            app = self.app
            self.nv = NativeVideo(
                backend, lambda cid: app.cams.services.get(cid),
                lambda cid: app.post(app.camera_action, "still", cid),
                lambda cid: self._js("ui.videoFull(%s)" % json.dumps(str(cid))),
                lambda: bool(app.settings["camera_stats"]),
                lambda: app.settings["theme"],
                on_record=lambda cid: app.post(app.camera_action, "record", cid),
                rec_since=app.cams.recording_since,
                on_light=lambda cid: app.post(app.camera_action, "light", cid),
                light_state=lambda cid: app.lights.info(str(cid)))
        except Exception:
            self.nv = None

    def _worker(self):
        self.window.events.loaded.wait()
        self._start_native_video()
        try:
            self._tray_only()
        except Exception:
            pass
        while True:
            op = self.ops.get()
            try:
                if not self._do(op):
                    return
            except Exception:
                pass          # النافذة انقفلت أو تأخرت: ما نوقف التطبيق

    def _do(self, op):
        win, kind = self.window, op[0]
        if kind == "render":
            with self._lock:
                snap, self._latest = self._latest, None
            if snap:
                snap = dict(snap, native_video=self.nv is not None)
                self._run_js(win, "window.ui && ui.render(%s)" % json.dumps(snap, ensure_ascii=False))
        elif kind == "js":
            self._run_js(win, "window.ui && " + op[1])
        elif kind == "show":
            win.show()
            try:
                win.restore()                  # لو كانت مصغّرة في شريط المهام
            except Exception:
                pass
            if op[1]:                          # التنبيه: نطلّعها فوق كل النوافذ لحظة
                win.on_top = True
                win.on_top = False
        elif kind == "title":
            for w, t in ((win, TITLE), (self.settings_window, "الإعدادات - Hatch"),
                         (self.log_window, "السجل - Hatch")):
                try:
                    if w is not None:
                        w.set_title(i18n.tr(t))
                except Exception:
                    pass
        elif kind == "hide":
            win.hide()
        elif kind == "mode":
            _, mode, w, h, x, y = op
            try:
                win.restore()                  # لو كانت مكبّرة أو مصغّرة
            except Exception:
                pass
            if x is None:                      # ما له مكان محفوظ: نخليها مكانها
                x, y = win.x, win.y
            try:                               # خط كبير: ما نخلي النافذة أكبر من الشاشة
                sc = self.webview.screens[0]
                w, h = min(w, sc.width - 20), min(h, sc.height - 60)
            except Exception:
                pass
            win.resize(w, h)
            x, y = self.safe_position(x, y, w, h)
            if (x, y) != (win.x, win.y):
                win.move(x, y)
            self._restore_px(mode)
            win.show()
        elif kind == "settings":
            sw = self.settings_window
            if sw is not None and not self._alive(sw):    # انقفلت وما وصلنا خبرها
                self.settings_window = sw = None
            if sw is not None:                            # مفتوحة: نقدّمها بس
                try:
                    sw.restore()
                    sw.show()
                    sw.on_top = True                      # فوق النافذة الرئيسية لحظة
                    sw.on_top = False
                    return True
                except Exception:
                    self.settings_window = None           # خربانة: نفتح وحدة جديدة
            z = self.app.fixed_scale()
            sw = self.webview.create_window(
                i18n.tr("الإعدادات - Hatch"), html=build_html(self.resource, page="settings"),
                js_api=Api(self.app, self, page="settings"),
                width=round(460 * z), height=min(round(760 * z), self._screen_height() - 60),
                min_size=(380, 420), background_color="#0d1424", text_select=False)
            sw.events.closed += self._settings_closed
            sw.events.shown += lambda: self._watch_moves(sw)
            self.settings_window = sw
        elif kind == "log":
            lw = self.log_window
            if lw is not None and not self._alive(lw):
                self.log_window = lw = None
            if lw is not None:                            # مفتوحة: نقدّمها بس
                try:
                    lw.restore()
                    lw.show()
                    lw.on_top = True
                    lw.on_top = False
                    return True
                except Exception:
                    self.log_window = None
            z = self.app.fixed_scale()
            lw = self.webview.create_window(
                i18n.tr("السجل - Hatch"), html=build_html(self.resource, page="log"),
                js_api=Api(self.app, self, page="log"),
                width=round(600 * z), height=min(round(780 * z), self._screen_height() - 60),
                min_size=(420, 460), background_color="#0d1424", text_select=True)
            lw.events.closed += self._log_closed
            lw.events.shown += lambda: self._watch_moves(lw)
            self.log_window = lw
        elif kind == "toast":
            self._close_toast()
            info = op[1]
            z = self.app.fixed_scale()
            w, h = round(380 * z), round((360 if info.get("img") else 190) * z)
            try:
                sc = self.webview.screens[0]
                x, y = sc.width - w - 16, sc.height - h - 64      # فوق شريط المهام
            except Exception:
                x = y = None
            tw = self.webview.create_window(
                i18n.tr(info.get("title") or TITLE), html=build_html(self.resource, page="toast"),
                js_api=Api(self.app, self, page="toast"), width=w, height=h, x=x, y=y,
                frameless=True, on_top=True, resizable=False, background_color="#0d1424",
                text_select=False)
            tw.events.closed += self._toast_closed
            self.toast_window = tw
        elif kind == "toast_close":
            self._close_toast()
        elif kind == "settings_close":
            if self.settings_window:
                self.settings_window.destroy()
        elif kind == "destroy":
            if self.nv:
                try:
                    self.nv.close()
                except Exception:
                    pass
            for extra in (self.settings_window, self.log_window, self.toast_window):
                if extra:
                    try:
                        extra.destroy()
                    except Exception:
                        pass
            win.destroy()
            return False
        return True
