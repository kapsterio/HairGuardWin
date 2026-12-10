from __future__ import annotations

import string
import unittest

from hairguard import i18n


class TestI18n(unittest.TestCase):
    def tearDown(self) -> None:
        i18n.set_language(None)

    def test_all_languages_have_identical_keys_and_placeholders(self) -> None:
        formatter = string.Formatter()
        en_table = i18n._TRANSLATIONS["en"]
        en_keys = set(en_table.keys())

        for lang in i18n.SUPPORTED_LANGUAGES:
            table = i18n._TRANSLATIONS[lang]
            self.assertEqual(set(table.keys()), en_keys, f"Key mismatch for {lang}")
            for key, en_val in en_table.items():
                en_fields = {f for _, f, _, _ in formatter.parse(en_val) if f is not None}
                lang_fields = {f for _, f, _, _ in formatter.parse(table[key]) if f is not None}
                self.assertEqual(lang_fields, en_fields, f"Placeholder mismatch for {lang}.{key}")

    def test_match_language(self) -> None:
        self.assertEqual(i18n.match_language("zh-CN"), "zh-Hans")
        self.assertEqual(i18n.match_language("zh_Hans_CN"), "zh-Hans")
        self.assertEqual(i18n.match_language("ru-RU"), "ru")
        self.assertEqual(i18n.match_language("fr_FR.UTF-8"), "fr")
        self.assertEqual(i18n.match_language("de-DE"), "de")
        self.assertEqual(i18n.match_language("en-US"), "en")
        self.assertIsNone(i18n.match_language("es-ES"))

    def test_set_language_and_fallback(self) -> None:
        i18n.set_language("de")
        self.assertEqual(i18n.tr("settings.title"), "Einstellungen")
        i18n.set_language("zh-CN")
        self.assertEqual(i18n.tr("settings.title"), "设置")
        i18n.set_language("ru")
        self.assertEqual(i18n.tr("settings.title"), "Настройки")
        i18n.set_language("fr")
        self.assertEqual(i18n.tr("settings.title"), "Réglages")
        i18n.set_language("ja-JP")
        self.assertEqual(i18n.tr("settings.title"), "Settings")


if __name__ == "__main__":
    unittest.main()
