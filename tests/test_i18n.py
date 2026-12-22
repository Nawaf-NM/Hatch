"""اللغة: الترجمة عند العرض، والعربي يبقى الأصل."""
import i18n


def teardown_function():
    i18n.set_language("ar")


def test_arabic_is_default_and_untouched():
    i18n.set_language("ar")
    assert i18n.tr("متصل وجاهز") == "متصل وجاهز" and not i18n.ltr()


def test_english_exact_patterns_and_times():
    assert i18n.available()["en"] == "English"
    assert i18n.set_language("en") == "en" and i18n.ltr()
    assert i18n.tr("متصل وجاهز") == "Online and ready"
    assert i18n.tr("جاهز · آخر أمر: القفل 5:41 م") == "Ready · last command: Close 5:41 PM"
    assert i18n.tr("من\u00a0حساس\u00a0القطعة · منذ\u00a011:06\u00a0ص") == "From the device sensor · since 11:06 AM"
    assert i18n.tr("صورة 5:41 م · اضغط للبث المباشر") == "Image 5:41 PM · click for live view"
    assert i18n.tr("الباب: مفتوح\nالاتصال: متصل") == "Door: Open\nConnection: Online"
    assert i18n.tr("كاميرا 2") == "Camera 2" and i18n.tr("6.1 ث") == "6.1 s"
    assert i18n.tr("اسم كتبه المستخدم") == "اسم كتبه المستخدم"      # ما له ترجمة: يبقى
    assert i18n.tr("  حفظ ") == "  Save "


def test_unknown_language_falls_back_to_arabic():
    assert i18n.set_language("xx") == "ar"
