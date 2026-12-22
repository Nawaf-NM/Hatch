"""رسم الأيقونة: شكل باب رولينق أمامي (تصميم B) بألوان زرقاء ليلية (تصميم A).
يُرسم بدقة 1024 ثم يُصغّر، والمقاسات الصغيرة (24 وأقل) بشرائح أقل وأعرض لتبقى واضحة."""
from PIL import Image, ImageDraw, ImageFilter

N = 1024
TOP, BOTTOM = (44, 92, 170), (18, 38, 82)      # تدرج الخلفية
DOOR_BG = (16, 34, 74)                          # الفراغ بين الشرائح
SLAT = (226, 236, 252)                          # الشرائح


def _gradient(size, top, bottom):
    img = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / (size - 1)
        d.line([(0, y), (size, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t)
                                                for i in range(3)) + (255,))
    return img


def _background(fill=None, pad=40, radius=220):
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    inner = N - 2 * pad
    mask = Image.new("L", (inner, inner), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, inner - 1, inner - 1], radius=radius, fill=255)
    layer = (Image.new("RGBA", (inner, inner), fill) if fill
             else _gradient(inner, TOP, BOTTOM))
    img.paste(layer, (pad, pad), mask)
    return img


def _door(simple):
    fg = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    d.rounded_rectangle([200, 220, 824, 830], radius=40, fill="white")      # الإطار
    d.rounded_rectangle([250, 300, 774, 830], radius=10, fill=DOOR_BG)      # فتحة الباب
    count, top, step, height = (3, 330, 150, 105) if simple else (6, 320, 72, 52)
    for i in range(count):
        y = top + i * step
        d.rounded_rectangle([270, y, 754, y + height], radius=10, fill=SLAT)
    d.rounded_rectangle([200, 220, 824, 290], radius=30, fill="white")      # صندوق الرولة
    return fg


def _with_shadow(layer, offset=18, blur=22, alpha=90):
    a = layer.split()[3].point(lambda v: v * alpha // 255)
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(a)
    out = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)), (0, offset))
    out.alpha_composite(layer)
    return out


def app_icon(size):
    simple = size <= 24
    img = _background()
    img.alpha_composite(_door(simple) if simple else _with_shadow(_door(simple)))
    return img.resize((size, size), Image.LANCZOS)


def state_icon(color, size=64):
    """أيقونة الشريط: نفس الشكل بلون الحالة (بدون تدرج، أوضح في المقاس الصغير)."""
    img = _background(fill=color)
    img.alpha_composite(_door(simple=True))
    return img.resize((size, size), Image.LANCZOS)
