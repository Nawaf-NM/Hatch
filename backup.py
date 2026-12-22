"""النسخة الاحتياطية الكاملة (zip):
- backup.json   الإعدادات (بدون أي كلمة مرور: هذي في keyring بس وما تطلع من الجهاز)
- oplog.jsonl   سجل العمليات
- snaps/*.jpg   لقطات الكاميرا
الاسترجاع يدمج السجل واللقطات مع الموجود (ما يمسح شي)، ويقبل ملف json القديم (الإعدادات بس)."""
import json
import os
import shutil
import zipfile

import camhub

MAX_JSON = 2_000_000
MAX_ZIP_ENTRY = 5_000_000          # أي ملف داخل النسخة أكبر من كذا يتجاهل
MAX_LOG = 20_000_000


def write_zip(path, data, log):
    counts = {"entries": 0, "snaps": 0}
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("backup.json", json.dumps(data, ensure_ascii=False, indent=2))
        records = log.entries()[1]
        z.writestr("oplog.jsonl", "".join(
            json.dumps({k: v for k, v in r.items() if k != "k"}, ensure_ascii=False) + "\n" for r in records))
        counts["entries"] = len(records)
        folder = camhub.snap_dir()
        try:
            names = sorted(n for n in os.listdir(folder) if camhub.SNAP_NAME.match(n))
        except OSError:
            names = []
        for n in names:
            z.write(os.path.join(folder, n), f"snaps/{n}", compress_type=zipfile.ZIP_STORED)
            counts["snaps"] += 1
    os.replace(tmp, path)
    return counts


def read(path):
    """يرجع (الإعدادات، فيها سجل أو لقطات؟). ValueError إذا الملف مو نسخة."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            try:
                info = z.getinfo("backup.json")
            except KeyError:
                raise ValueError("الملف ما فيه backup.json")
            if info.file_size > MAX_JSON:
                raise ValueError("الملف كبير")
            data = json.loads(z.read(info).decode("utf-8"))
            extras = any(n == "oplog.jsonl" or n.startswith("snaps/") for n in z.namelist())
        return data, extras
    if os.path.getsize(path) > MAX_JSON:
        raise ValueError("الملف كبير")
    with open(path, encoding="utf-8") as f:
        return json.load(f), False


def restore_extras(path, log):
    """يضيف السجل واللقطات من النسخة. أسماء اللقطات تتفحص (ما ينكتب أي ملف برا مجلد اللقطات)."""
    added = {"entries": 0, "snaps": 0}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith("snaps/"):
                target = camhub.snap_path(name[len("snaps/"):])
                if not target or info.file_size > MAX_ZIP_ENTRY or os.path.exists(target):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target + ".tmp", "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(target + ".tmp", target)
                added["snaps"] += 1
            elif name == "oplog.jsonl" and info.file_size <= MAX_LOG:
                records = []
                for line in z.read(info).decode("utf-8", "replace").splitlines():
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    records.append(r)
                added["entries"] = log.merge(records)
    camhub.prune_snaps()
    return added
