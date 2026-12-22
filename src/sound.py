"""أصوات التنبيه (ويندوز): نغمتين لما ينفتح الباب، وتحذير لما الباب ما يتحرك، وإنذار للغياب.
الأصوات تنولد مرة وحدة كملفات wav صغيرة في %APPDATA%\\Hatch وتشتغل بدون انتظار."""
import hashlib
import math
import os
import struct
import sys
import wave

from settings import app_dir

RATE = 22050
# (التردد، المدة بالثواني) لكل نغمة، و0 = سكوت
TONES = {
    "open": "chime",                                                     # نغمة هادئة جداً
    "warn": [(880, 0.12), (0, 0.06), (880, 0.12), (0, 0.06), (660, 0.3)],  # تحذير
    "alarm": [(1046, 0.22), (784, 0.22)] * 5,                             # إنذار الغياب
}


def chime(rate=RATE):
    """جرس ناعم وخفيف: نغمة منخفضة تبدأ بهدوء وتتلاشى ببطء، بصوت منخفض جداً."""
    n = int(rate * 1.1)
    out = []
    for i in range(n):
        t = i / rate
        env = min(1.0, t / 0.06) * math.exp(-t / 0.28)      # دخول هادئ وتلاشي طويل
        v = math.sin(2 * math.pi * 523.25 * t) + 0.12 * math.sin(2 * math.pi * 1046.5 * t)
        out.append(int(2000 * env * v))
    return out


def samples(tones, rate=RATE):
    if tones == "chime":
        return chime(rate)
    out = []
    for freq, dur in tones:
        n = int(rate * dur)
        for i in range(n):
            if not freq:
                out.append(0)
                continue
            fade = min(1.0, i / (rate * 0.01), (n - i) / (rate * 0.06))   # بدون طقطقة
            out.append(int(9000 * fade * math.sin(2 * math.pi * freq * i / rate)))
    return out


def path(kind):
    # بصمة النغمة في الاسم: لو تغيّرت النغمة ينولد ملف جديد بدل القديم
    tag = hashlib.sha1(repr(TONES[kind]).encode()).hexdigest()[:6]
    return os.path.join(app_dir(), f"sound-{kind}-{tag}.wav")


def ensure(kind):
    p = path(kind)
    if not os.path.exists(p):
        for old in os.listdir(os.path.dirname(p)):               # النسخ القديمة من نفس الصوت
            if old.startswith(f"sound-{kind}") and old.endswith(".wav") and old != os.path.basename(p):
                try:
                    os.remove(os.path.join(os.path.dirname(p), old))
                except OSError:
                    pass
        data = samples(TONES[kind])
        tmp = p + ".tmp"
        with wave.open(tmp, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(struct.pack("<%dh" % len(data), *data))
        os.replace(tmp, p)
    return p


def play(kind):
    """يشغّل الصوت بدون ما ينتظر. أي خطأ يتجاهل (الصوت مو ضروري)."""
    if kind not in TONES or sys.platform != "win32":
        return False
    try:
        import winsound
        winsound.PlaySound(ensure(kind), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        return True
    except Exception:
        return False
