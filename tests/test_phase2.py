import os
import time

import pytest

from oplog import OpLog


def read(log):
    return open(log.path, encoding="utf-8-sig").read().splitlines()


def test_log_line_format(garage_home):
    log = OpLog()
    log.on_result("open", "hotkey", "ok", "انرسل أمر الفتح")
    log.on_result("quarter", "cli", "failed", "ConnectionError: x\nراقب الباب", 2.5)
    lines = read(log)
    assert log.path == os.path.join(str(garage_home), "hatch.log")
    assert lines[0].split(" | ")[1:] == ["الفتح", "اختصار", "نجح"]
    assert lines[1].split(" | ")[1:] == ["فتح ربع (2.5 ث)", "سطر الأوامر", "فشل",
                                         "ConnectionError: x راقب الباب"]


def test_log_never_contains_credentials(garage_home):
    log = OpLog()
    log.add_secrets("me@example.com", "S3cret!")
    log.on_result("open", "ui", "failed", "Bad login for me@example.com pw S3cret!")
    text = open(log.path, encoding="utf-8-sig").read()
    assert "me@example.com" not in text and "S3cret!" not in text and "***" in text


def test_log_rotation(garage_home):
    log = OpLog(max_bytes=200)
    for _ in range(10):
        log.write("open", "ui", "ok")
    assert os.path.exists(log.path + ".1")
    assert os.path.getsize(log.path) < 400


def test_log_entries_for_window(garage_home):
    log = OpLog()
    log.add_secrets("me@example.com")
    log.on_result("quarter", "hotkey", "ok", "", 6.1)
    log.on_result("open", "cli", "failed", "bad me@example.com")
    log.write("حساس الباب", "sensor", "info", "مفتوح")
    log.write("تسجيل المدخل", "camera", "ok", "a.mp4")
    log.write("تنبيه الفتح الطويل", "alert", "info", "تجاهل")
    size, e = log.entries()
    assert [r["k"] for r in e] == ["cmd", "cmd", "sensor", "camera", "alert"]
    assert e[0]["a"] == "quarter" and e[0]["sec"] == 6.1 and e[0]["s"] == "hotkey"
    assert "me@example.com" not in open(log.json_path, encoding="utf-8").read()
    assert log.entries()[0] == size


def test_old_text_log_is_imported_once(garage_home):
    log = OpLog()
    with open(log.path, "w", encoding="utf-8-sig") as f:
        f.write("2026-12-20 08:11:02 | الفتح | الواجهة | نجح\n"
                "سطر خربان\n"
                "2026-12-20 08:12:00 | فتح ربع (6.1 ث) | اختصار | فشل | TimeoutError: x\n")
    e = log.entries()[1]
    assert [(r["a"], r["s"], r["st"]) for r in e] == [("open", "ui", "ok"), ("quarter", "hotkey", "failed")]
    assert e[1]["sec"] == 6.1 and e[1]["d"] == "TimeoutError: x"
    log.write("close", "ui", "ok")
    assert len(log.entries()[1]) == 3


def test_log_window_keeps_last_entries(garage_home, monkeypatch):
    import oplog
    monkeypatch.setattr(oplog, "JSON_MAX_BYTES", 2000)
    monkeypatch.setattr(oplog, "MAX_ENTRIES", 5)
    log = OpLog()
    for i in range(40):
        log.write("open", "ui", "ok", str(i))
    e = log.entries()[1]
    assert len(e) <= 40 and e[-1]["d"] == "39"
    assert len(log._read_json()) < 40


def test_log_csv_export(garage_home):
    log = OpLog()
    log.on_result("half", "ui", "ok", "", 12.3)
    rows = log.csv_text().splitlines()
    assert rows[0].split(",")[:3] == ["التاريخ", "الوقت", "العملية"]
    assert "فتح نصف (12.3)" in rows[1] and "نجح" in rows[1]
