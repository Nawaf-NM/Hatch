"""تنبيه الفتح الطويل (تنبيه فقط، بدون قفل تلقائي).
يعتمد على حساس القطعة MSG100؛ وإذا ما وصلت قراءة منه يرجع لآخر أمر أُرسل."""
import time

SNOOZE_SECONDS = 5 * 60


class OpenAlert:
    """منطق التوقيت فقط، بدون واجهة (قابل للاختبار).
    يأخذ (حالة، وقت): "open" يبدأ العد، وأي حالة ثانية تلغيه."""

    def __init__(self, minutes):
        self.minutes = minutes
        self.open_at = None     # وقت نبضة الفتح التي نراقبها
        self.due = None         # موعد التنبيه، None = تجاهل
        self.showing = False

    def update(self, last_command, now):
        """يرجع True إذا يجب إظهار التنبيه الآن."""
        if self.minutes <= 0 or not last_command or last_command[0] != "open":
            self.open_at = self.due = None
            return False
        if last_command[1] != self.open_at:          # فتح جديد: نبدأ من جديد
            self.open_at = last_command[1]
            self.due = self.open_at + self.minutes * 60
            self.showing = False
        return self.due is not None and now >= self.due and not self.showing

    def door_open(self):
        return self.open_at is not None

    def minutes_open(self, now):
        return int((now - self.open_at) // 60) if self.open_at else 0

    def snooze(self, now, seconds=SNOOZE_SECONDS):
        self.due = now + seconds
        self.showing = False

    def ignore(self):
        self.due = None
        self.showing = False

    def set_minutes(self, minutes):
        self.minutes = minutes
        if self.open_at is not None and self.due is not None and not self.showing:
            self.due = self.open_at + minutes * 60


def now():
    return time.time()
