# -*- coding: utf-8 -*-

from pathlib import Path

from odoo.tests import TransactionCase
import polib

I18N = Path(__file__).resolve().parents[1] / "i18n"


def _read(path):
    return {entry.msgid: entry.msgstr for entry in polib.pofile(str(path)) if entry.msgid}


class TestXtdDashboardI18n(TransactionCase):
    def test_spanish_translation_covers_server_messages(self):
        self.assertEqual(
            _read(I18N / "es.po").get("Only internal users can change the dashboard."),
            "Solo los usuarios internos pueden modificar el dashboard.",
        )

    def test_translation_has_no_stale_entries(self):
        template = _read(I18N / "xtendoo_xtd_dashboard.pot")
        translated = {src for src, value in _read(I18N / "es.po").items() if value}

        self.assertFalse(translated - set(template), "es.po tiene entradas que ya no existen en el .pot")
