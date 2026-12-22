"""لغة البرنامج. النصوص تنكتب بالعربي في كل مكان، والترجمة تصير عند العرض.

ملف اللغة webui/lang/<code>.json: {"name", "dir", "time": {"ص": "AM", ...}, "text": {عربي: ترجمة}}.
{} في النص العربي = جزء متغير (رقم، وقت، اسم...) ويترجم هو بعد لو له ترجمة.
نفس الطريقة بالضبط في app.js (ترجمة الصفحة). لإضافة لغة: ملف json جديد بس."""
import json
import os
import re
import threading

AR = re.compile("[\u0600-\u06FF]")
TIME = re.compile(r"^(\d{1,2}:\d{2})\s*([\u0635\u0645])$")      # 5:41 م
SEP = " · "
NAMES = {"ar": "العربية"}

_lock = threading.Lock()
_lang = "ar"
_data = None
_pats = []
_cache = {}
_loaded = {}
_resource = None


def use(resource):
    """مكان ملفات البرنامج (داخل hatch.exe)."""
    global _resource
    _resource = resource


def ltr():
    """اتجاه الكتابة للغة الحالية: True = من اليسار."""
    return _data is not None and _data.get("dir", "ltr") == "ltr"


def lang_dir(resource=None):
    resource = resource or _resource
    if resource:
        return os.path.dirname(resource(os.path.join("webui", "lang", "en.json")))
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "webui", "lang")


def available(resource=None):
    """{code: الاسم}: العربية دايماً، والباقي من ملفات اللغة."""
    out = dict(NAMES)
    try:
        for name in sorted(os.listdir(lang_dir(resource))):
            code = name[:-5]
            if name.endswith(".json") and re.fullmatch(r"[a-z]{2}", code):
                data = load(code, resource)
                if data:
                    out[code] = data.get("name", code)
    except OSError:
        pass
    return out


def load(code, resource=None):
    if code in _loaded:
        return _loaded[code]
    try:
        with open(os.path.join(lang_dir(resource), f"{code}.json"), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data.get("text"), dict):
            data = None
    except (OSError, ValueError):
        data = None
    _loaded[code] = data
    return data


def compile_patterns(text):
    """المفاتيح اللي فيها {}: الأطول (الأدق) أول."""
    pats = []
    for key, val in text.items():
        if "{}" in key:
            rx = re.compile("^" + re.escape(key).replace(r"\{\}", "(.+?)") + "$", re.S)
            pats.append((len(key.replace("{}", "")), rx, val))
    pats.sort(key=lambda p: -p[0])
    return [(rx, val) for _, rx, val in pats]


def set_language(code, resource=None):
    global _lang, _data, _pats
    data = load(code, resource) if code != "ar" else None
    with _lock:
        _lang, _data = (code, data) if data else ("ar", None)
        _pats = compile_patterns(data["text"]) if data else []
        _cache.clear()
    return _lang


def language():
    return _lang


def tr(s):
    """النص بلغة البرنامج (أو نفسه لو ما له ترجمة)."""
    if _data is None or not isinstance(s, str) or not AR.search(s):
        return s
    hit = _cache.get(s)
    if hit is None:
        hit = _cache[s] = _tr(s)
    return hit


def fill(template, groups):
    parts = template.split("{}")
    out = parts[0]
    for i, rest in enumerate(parts[1:]):
        out += (groups[i] if i < len(groups) else "") + rest
    return out


def _tr(s):
    s = s.replace("\u00a0", " ")                # مسافة ثابتة (للعربي) = مسافة عادية
    core = s.strip()
    if not core:
        return s
    lead, trail = s[:len(s) - len(s.lstrip())], s[len(s.rstrip()):]
    text = _data["text"]
    if core in text:
        return lead + text[core] + trail
    m = TIME.match(core)
    if m:
        return lead + m.group(1) + " " + _data.get("time", {}).get(m.group(2), m.group(2)) + trail
    if "\n" in core:
        return lead + "\n".join(tr(x) for x in core.split("\n")) + trail
    for rx, val in _pats:
        m = rx.match(core)
        if m:
            return lead + fill(val, [tr(g) for g in m.groups()]) + trail
    if SEP in core:
        return lead + SEP.join(tr(x) for x in core.split(SEP)) + trail
    return s


def page_data(resource=None):
    """للصفحة: كل ملفات اللغة (الترجمة نفسها تصير في app.js)."""
    out = {}
    for code in available(resource):
        if code != "ar":
            data = load(code, resource)
            if data:
                out[code] = data
    return out
