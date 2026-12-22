"""أيقونة شريط المهام (pystray) وإشعارات ويندوز."""
import threading

from i18n import tr
from icon_art import state_icon

COLORS = {
    "offline": "#8a8a8a",   # رمادي: غير متصل
    "ready": "#2e9e5b",     # أخضر: جاهز
    "moving": "#e8891c",    # برتقالي: يتحرك / جاري الإرسال
    "error": "#d13438",     # أحمر: خطأ
}
STATE_TEXT = {"offline": "غير متصل", "ready": "متصل", "moving": "متصل", "error": "خطأ"}


def make_image(color, size=64):
    """شكل الباب بلون الحالة."""
    return state_icon(color, size)


class Tray:
    def __init__(self, on_command, on_show, on_exit, on_mode=None, on_away=None, away=None):
        import pystray  # استيراد متأخر: يحتاج بيئة رسومية
        self.pystray = pystray
        item, sep = pystray.MenuItem, pystray.Menu.SEPARATOR
        menu = pystray.Menu(
            item(lambda _i: tr("فتح النافذة"), lambda: on_show(), default=True),
            sep,
            item(lambda _i: tr("فتح"), lambda: on_command("open")),
            item(lambda _i: tr("قفل"), lambda: on_command("close")),
            item(lambda _i: tr("إيقاف"), lambda: on_command("stop")),
            item(lambda _i: tr("فتح ربع"), lambda: on_command("quarter")),
            item(lambda _i: tr("فتح نصف"), lambda: on_command("half")),
            sep,
            item(lambda _i: tr("وضع العرض"), pystray.Menu(
                item(lambda _i: tr("مصغّر"), lambda: on_mode and on_mode("mini")),
                item(lambda _i: tr("طولي"), lambda: on_mode and on_mode("main")),
                item(lambda _i: tr("عريض"), lambda: on_mode and on_mode("wide")),
                item(lambda _i: tr("الكاميرات"), lambda: on_mode and on_mode("grid")),
            )),
            sep,
            item(lambda _i: tr("وضع الغياب"), lambda: on_away and on_away(),
                 checked=lambda _i: bool(away and away())),
            sep,
            item(lambda _i: tr("خروج"), lambda: on_exit()),
        )
        self.images = {k: make_image(v) for k, v in COLORS.items()}
        self.icon = pystray.Icon("hatch", self.images["offline"], tr("Hatch: غير متصل"), menu)
        self.notifications = True

    def start(self):
        threading.Thread(target=self.icon.run, daemon=True, name="tray").start()

    def set_state(self, state, message=""):
        self.icon.icon = self.images.get(state, self.images["offline"])
        self._state, self._message = state, message
        self._title()

    def set_door(self, is_open):
        self._door = {True: "مفتوح", False: "مغلق"}.get(is_open, "غير معروف")
        self._title()

    def _title(self):
        state = getattr(self, "_state", "offline")
        title = f"الباب: {getattr(self, '_door', 'غير معروف')}"
        title += f"\nالاتصال: {STATE_TEXT.get(state, state)}"
        if getattr(self, "_message", ""):
            title += f"\n{self._message}"
        self.icon.title = tr(title)[:120]   # ويندوز يقص التلميح الطويل

    def notify(self, title, message):
        if not self.notifications:
            return
        try:
            self.icon.notify(tr(message), tr(title))
        except Exception:
            pass

    def relabel(self):
        """تغيّرت اللغة: القائمة والتلميح من جديد."""
        try:
            self.icon.update_menu()
        except Exception:
            pass
        self._title()

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass
