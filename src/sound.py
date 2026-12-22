"""أصوات التنبيه (ويندوز): نغمتين لما ينفتح الباب، وتحذير لما الباب ما يتحرك، وإنذار للغياب.
الأصوات تنولد مرة وحدة كملفات wav صغيرة في %APPDATA%\\Hatch وتشتغل بدون انتظار."""
import math
import os
import struct
import sys
import wave

from settings import app_dir

RATE = 22050
# (التردد، المدة بالثواني) لكل نغمة، و0 = سكوت
TONES = {
    "open": [(784, 0.16), (0, 0.04), (988, 0.32)],                       # دينق دونق
    "warn": [(880, 0.12), (0, 0.06), (880, 0.12), (0, 0.06), (660, 0.3)],  # تحذير
    "alarm": [(1046, 0.22), (784, 0.22)] * 5,                             # إنذار الغياب
}


def samples(tones, rate=RATE):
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
    return os.path.join(app_dir(), f"sound-{kind}.wav")


def ensure(kind):
    p = path(kind)
    if not os.path.exists(p):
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
