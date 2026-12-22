"""يولّد hatch.ico: كل مقاس مرسوم لوحده (المقاسات الصغيرة مبسطة لتبقى واضحة)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from icon_art import app_icon  # noqa: E402

SIZES = [256, 128, 64, 48, 32, 24, 16]

if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hatch.ico")
    images = [app_icon(s) for s in SIZES]
    images[0].save(out, sizes=[(s, s) for s in SIZES], append_images=images[1:])
    print(out)
