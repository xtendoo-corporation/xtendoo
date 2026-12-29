# -*- coding: utf-8 -*-

import xml.etree.ElementTree as ET
from pathlib import Path

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

MODULE_PATH = Path(__file__).resolve().parents[1]


# post_install: crear usuarios necesita el registro completo (otros módulos
# añaden columnas obligatorias a res.partner).
@tagged("post_install", "-at_install")
class TestXtdDashboardAccess(TransactionCase):
    """Permisos y saneado del dashboard con usuarios reales (no superusuario)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.internal = new_test_user(cls.env, login="xtd_dash_internal", groups="base.group_user")
        cls.other = new_test_user(cls.env, login="xtd_dash_other", groups="base.group_user")
        cls.portal = new_test_user(cls.env, login="xtd_dash_portal", groups="base.group_portal")
        cls.service = cls.env["xtd.dashboard.service"]
        cls.global_block_ids = [
            block["block_id"] for block in cls.service.get_dashboard_layout()["blocks"]
        ]

    def _custom_block(self):
        return self.env["xtd.dashboard.block"].create({
            "name": "Contactos",
            "technical_key": "custom_res_partner_access_test",
            "block_type": "list",
            "component": "generic_list",
            "model_name": "res.partner",
            "config": {"fields": ["display_name"], "limit": 5},
        })

    def test_internal_user_cannot_edit_global_layout(self):
        layout = self.service.with_user(self.internal).get_dashboard_layout()

        self.assertEqual(layout["mode"], "global")
        self.assertFalse(layout["can_edit"])

    def test_internal_user_can_start_custom_dashboard(self):
        """Con el dashboard personalizado activado y sin líneas propias el
        usuario ve el diseño global, pero tiene que poder editarlo."""
        service = self.service.with_user(self.internal)
        # Lo que este usuario ve del diseño global (según sus permisos).
        visible_ids = [b["block_id"] for b in service.get_dashboard_layout()["blocks"]]
        self.internal.xtd_use_custom_dashboard = True

        layout = service.get_dashboard_layout()

        self.assertEqual(layout["mode"], "user")
        self.assertTrue(layout["can_edit"])
        self.assertTrue(layout["can_customize"])
        self.assertEqual([b["block_id"] for b in layout["blocks"]], visible_ids)

    def test_internal_user_saves_own_layout_without_touching_global(self):
        self.internal.xtd_use_custom_dashboard = True
        service = self.service.with_user(self.internal)
        blocks = list(reversed(service.get_dashboard_layout()["blocks"]))
        visible_ids = [b["block_id"] for b in reversed(blocks)]

        saved = service.save_dashboard_layout(blocks)

        self.assertEqual(
            [b["block_id"] for b in saved["blocks"]],
            list(reversed(visible_ids)),
        )
        own_lines = self.env["xtd.dashboard.user.layout"].search([
            ("user_id", "=", self.internal.id),
        ])
        self.assertEqual(len(own_lines), len(visible_ids))
        # El diseño global y el de otro usuario siguen igual.
        self.assertEqual(
            [b["block_id"] for b in self.service.get_dashboard_layout()["blocks"]],
            self.global_block_ids,
        )
        self.assertFalse(self.env["xtd.dashboard.user.layout"].search([
            ("user_id", "=", self.other.id),
        ]))

    def test_internal_user_without_custom_flag_cannot_save(self):
        service = self.service.with_user(self.internal)
        blocks = list(reversed(service.get_dashboard_layout()["blocks"]))

        service.save_dashboard_layout(blocks)

        self.assertEqual(
            [b["block_id"] for b in self.service.get_dashboard_layout()["blocks"]],
            self.global_block_ids,
        )

    def test_portal_user_cannot_change_dashboard(self):
        self.portal.sudo().res_users_settings_id  # asegura que existe el registro de ajustes
        service = self.service.with_user(self.portal)

        with self.assertRaises(AccessError):
            service.save_dashboard_layout([{"block_id": self.global_block_ids[0]}])
        with self.assertRaises(AccessError):
            service.get_dashboard_layout()

    def test_save_ignores_invalid_blocks_and_sizes(self):
        first = self._custom_block()
        second = first.copy({"technical_key": "custom_res_partner_access_test_2"})
        blocks = [
            {"block_id": first.id, "size": "enorme"},
            {"block_id": 999999999, "size": "small"},
            {"block_id": first.id, "size": "small"},  # repetido
            {"block_id": second.id, "size": "large"},
        ]

        saved = self.service.save_dashboard_layout(blocks)

        self.assertEqual(
            [(b["block_id"], b["size"]) for b in saved["blocks"]],
            [(first.id, "medium"), (second.id, "large")],
        )

    def test_save_does_not_freeze_block_config_in_layout_line(self):
        """El cliente devuelve la configuración fusionada: en la línea solo se
        guarda lo que el usuario decide (oculto o no)."""
        block = self._custom_block()
        line = self.env["xtd.dashboard.layout"].create({"block_id": block.id})
        blocks = self.service.get_dashboard_layout()["blocks"]
        sent = next(b for b in blocks if b["block_id"] == block.id)
        self.assertIn("field_labels", sent["config"])
        sent["config"]["hidden"] = True
        sent["config"]["domain"] = [("id", ">", 0)]

        self.service.save_dashboard_layout(blocks)

        self.assertEqual(line.config, {"hidden": True})
        # Un cambio posterior del bloque se sigue viendo.
        block.config = {"fields": ["display_name"], "limit": 9}
        updated = next(
            b for b in self.service.get_dashboard_layout()["blocks"] if b["block_id"] == block.id
        )
        self.assertEqual(updated["config"]["limit"], 9)
        self.assertNotIn("domain", updated["config"])

    def test_saving_keeps_blocks_the_user_cannot_see(self):
        """Un administrador sin acceso a un módulo no le quita el bloque a los demás."""
        block = self.env["xtd.dashboard.block"].create({
            "name": "Sin acceso",
            "technical_key": "test_hidden_model",
            "block_type": "list",
            "component": "generic_list",
            "model_name": "modelo.no.instalado",
        })
        line = self.env["xtd.dashboard.layout"].create({"block_id": block.id})
        layout = self.service.get_dashboard_layout()
        self.assertNotIn("test_hidden_model", [b["key"] for b in layout["blocks"]])

        self.service.save_dashboard_layout(layout["blocks"])

        self.assertTrue(line.visible)

    def test_internal_user_gets_no_library_without_edit_rights(self):
        layout = self.service.with_user(self.internal).get_dashboard_layout()

        self.assertEqual(layout["available_blocks"], [])

    def test_default_layout_data_survives_module_updates(self):
        """El diseño global se guarda sobre los registros de datos: tienen que
        ir en noupdate y no redefinirse en otro fichero."""
        root = ET.parse(MODULE_PATH / "data" / "xtd_dashboard_blocks.xml").getroot()
        layout_records = root.findall(".//record[@model='xtd.dashboard.layout']")
        protected = root.findall("./data[@noupdate='1']/record[@model='xtd.dashboard.layout']")
        self.assertTrue(layout_records)
        self.assertEqual(len(layout_records), len(protected))
        other = ET.parse(MODULE_PATH / "data" / "xtd_dashboard_available_blocks.xml").getroot()
        self.assertFalse(other.findall(".//record[@model='xtd.dashboard.layout']"))

    def test_block_definitions_do_not_force_the_active_flag(self):
        """Activar o desactivar un bloque debe sobrevivir a las actualizaciones."""
        for path in (MODULE_PATH / "data").glob("*.xml"):
            for record in ET.parse(path).getroot().iter("record"):
                if record.get("model") == "xtd.dashboard.block":
                    self.assertFalse(record.findall("field[@name='active']"), record.get("id"))

    def test_activities_block_uses_current_user_and_real_action(self):
        js = (MODULE_PATH / "static/src/components/blocks/activities.js").read_text(encoding="utf-8")

        self.assertIn('[["user_id", "=", user.userId]]', js)
        self.assertIn('doAction("mail.mail_activity_action")', js)
        self.assertEqual(self.env.ref("mail.mail_activity_action")._name, "ir.actions.act_window")
