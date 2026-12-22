"""سجل العمليات في %APPDATA%\\Hatch:
- hatch.log   نص للقراءة: الوقت | الأمر | المصدر | النتيجة | تفاصيل
- oplog.jsonl  نفس العمليات كبيانات (سطر JSON لكل عملية) لنافذة السجل
لا يُكتب فيه إيميل أو كلمة مرور: أي نص يطابقهما يُستبدل بـ ***."""
import csv
import io
import json
import os
import re
import threading
import time

from core import NAMES, SOURCES
from settings import app_dir

STATUS = {"ok": "نجح", "failed": "فشل", "rejected": "لم يُرسل", "cancelled": "أُلغي",
          "info": "-"}
MAX_BYTES = 1_000_000
MAX_ENTRIES = 5000                 # نافذة السجل تحفظ آخر 5000 عملية
JSON_MAX_BYTES = 3_000_000         # بعدها نقص الملف لآخر MAX_ENTRIES
_SECONDS = re.compile(r"^(.*?)\s*\((\d+(?:\.\d+)?) ث\)$")


def kind_of(action, source):
    """نوع العملية لتصنيف النافذة: cmd | sensor | camera | alert."""
    if action in NAMES or action == "المعايرة" or source == "calibration":
        return "cmd"
    if source == "sensor":
        return "sensor"
    if source == "alert":
        return "alert"
    if source == "camera" or "الكاميرا" in action or "تسجيل" in action:
        return "camera"
    return "cmd" if source == "cli" else "other"


class OpLog:
    def __init__(self, path=None, max_bytes=MAX_BYTES, json_path=None):
        if not path:
            path = os.path.join(app_dir(), "hatch.log")
            old = os.path.join(os.path.dirname(path), "garage.log")
            if os.path.exists(old) and not os.path.exists(path):
                try:
                    os.replace(old, path)
                except OSError:
                    pass
        self.path = path
        self.json_path = json_path or os.path.join(os.path.dirname(self.path), "oplog.jsonl")
        self.max_bytes = max_bytes
        self.secrets = set()
        self._lock = threading.Lock()
        self._cache = None                 # (حجم الملف، العمليات)

    def add_secrets(self, *values):
        self.secrets.update(v for v in values if v and len(v) >= 3)

    def _clean(self, text):
        text = " ".join(str(text).split())      # سطر واحد
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text.replace("|", "/")

    def write(self, action, source, status, detail="", seconds=None, img=None):
        name = NAMES.get(action, action)
        if seconds is not None:
            name += f" ({seconds:g} ث)"
        parts = [time.strftime("%Y-%m-%d %H:%M:%S"), name,
                 SOURCES.get(source, source), STATUS.get(status, status)]
        if detail:
            parts.append(detail)
        line = " | ".join(self._clean(p) for p in parts) + "\n"
        record = {"t": round(time.time(), 3), "a": self._clean(action), "s": self._clean(source),
                  "st": status, "d": self._clean(detail) if detail else ""}
        if seconds is not None:
            record["sec"] = seconds
        if img:
            record["img"] = img                # لقطة الكاميرا (اسم الملف في snaps)
        with self._lock:
            self._write_json(record)
            try:
                if os.path.getsize(self.path) > self.max_bytes:
                    os.replace(self.path, self.path + ".1")
            except OSError:
                pass
            with open(self.path, "a", encoding="utf-8-sig" if not os.path.exists(self.path)
                      else "utf-8") as f:
                f.write(line)

    # ---------- البيانات لنافذة السجل ----------
    def _write_json(self, record):
        try:
            if not os.path.exists(self.json_path):
                self._migrate()
            with open(self.json_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            if os.path.getsize(self.json_path) > JSON_MAX_BYTES:
                keep = self._read_json()[-MAX_ENTRIES:]
                self._save_json(keep)
        except OSError:
            pass

    def _save_json(self, records):
        tmp = self.json_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, self.json_path)

    def _read_json(self):
        out = []
        try:
            with open(self.json_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue           # سطر ناقص (انقطاع كهرباء مثلاً)
                    if isinstance(r, dict) and "t" in r:
                        out.append(r)
        except OSError:
            pass
        return out

    def _migrate(self):
        """أول مرة: السجل النصي القديم يتحول لبيانات عشان يظهر في النافذة."""
        records = []
        names = {v: k for k, v in NAMES.items()}
        sources = {v: k for k, v in SOURCES.items()}
        statuses = {v: k for k, v in STATUS.items() if k != "info"}
        for path in (self.path + ".1", self.path):
            try:
                with open(path, encoding="utf-8-sig") as f:
                    lines = f.read().splitlines()
            except OSError:
                continue
            for line in lines:
                parts = [p.strip() for p in line.split(" | ")]
                if len(parts) < 4:
                    continue
                try:
                    t = time.mktime(time.strptime(parts[0], "%Y-%m-%d %H:%M:%S"))
                except ValueError:
                    continue
                name, seconds = parts[1], None
                m = _SECONDS.match(name)
                if m:
                    name, seconds = m.group(1), float(m.group(2))
                r = {"t": t, "a": names.get(name, name), "s": sources.get(parts[2], parts[2]),
                     "st": statuses.get(parts[3], "info"), "d": " | ".join(parts[4:])}
                if seconds is not None:
                    r["sec"] = seconds
                records.append(r)
        self._save_json(records[-MAX_ENTRIES:])

    def entries(self):
        """آخر MAX_ENTRIES عملية (الأقدم أولاً)، مع النوع. تُقرأ من جديد إذا تغيّر الملف
        (أمر من سطر الأوامر يكتب من برنامج ثاني)."""
        with self._lock:
            if not os.path.exists(self.json_path):
                try:
                    self._migrate()
                except OSError:
                    return []
            try:
                size = os.path.getsize(self.json_path)
            except OSError:
                size = -1
            if self._cache is None or self._cache[0] != size:
                records = self._read_json()[-MAX_ENTRIES:]
                for r in records:
                    r["k"] = kind_of(r.get("a", ""), r.get("s", ""))
                self._cache = (size, records)
            return size, self._cache[1]

    def merge(self, records):
        """من نسخة احتياطية: يضيف العمليات اللي مو موجودة (نفس الوقت والعملية والحالة = موجودة).
        يرجع كم وحدة انضافت."""
        keep = ("t", "a", "s", "st", "d", "sec", "img")
        with self._lock:
            if not os.path.exists(self.json_path):
                self._migrate()
            have = self._read_json()
            seen = {(r.get("t"), r.get("a"), r.get("st")) for r in have}
            new = []
            for r in records:
                if not isinstance(r, dict) or not isinstance(r.get("t"), (int, float)):
                    continue
                r = {k: r[k] for k in keep if k in r and isinstance(r[k], (str, int, float))}
                key = (r.get("t"), r.get("a"), r.get("st"))
                if key in seen:
                    continue
                seen.add(key)
                new.append(r)
            if new:
                merged = sorted(have + new, key=lambda r: r["t"])[-MAX_ENTRIES:]
                self._save_json(merged)
                self._cache = None
        return len(new)

    def csv_text(self, tr=lambda s: s):
        """كل العمليات كـ CSV (يفتح في Excel)."""
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([tr(h) for h in ("التاريخ", "الوقت", "العملية", "المصدر", "الحالة", "التفاصيل")])
        for r in reversed(self.entries()[1]):
            lt = time.localtime(r["t"])
            name = tr(NAMES.get(r.get("a"), r.get("a", "")))
            if r.get("sec") is not None:
                name += f" ({r['sec']:g})"
            w.writerow([time.strftime("%Y-%m-%d", lt), time.strftime("%H:%M:%S", lt), name,
                        tr(SOURCES.get(r.get("s"), r.get("s", ""))),
                        tr(STATUS.get(r.get("st"), r.get("st", ""))), tr(r.get("d", ""))])
        return buf.getvalue()

    def on_result(self, cmd, source, status, message, seconds=None, img=None):
        """يُربط بـ Controller.on_result."""
        detail = "" if status == "ok" else message
        self.write(cmd, source, status, detail, seconds, img)

    def open(self):
        if not os.path.exists(self.path):
            open(self.path, "a", encoding="utf-8-sig").close()
        if hasattr(os, "startfile"):
            os.startfile(self.path)       # يفتح بالمحرر الافتراضي (Notepad)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", self.path])
