# -*- coding: utf-8 -*-

import inspect
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


# Las consultas de la biblioteca usan campos de módulos que no son dependencia
# (stock...): necesitan el registro completo.
@tagged("post_install", "-at_install")
class TestXtdDashboard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref("base.user_admin").sudo()
        # Bloques propios sobre contactos: el diseño tiene siempre varios,
        # aunque no estén instalados ventas, compras ni contabilidad.
        for index in (1, 2):
            block = cls.env["xtd.dashboard.block"].create({
                "name": f"Contactos {index}",
                "technical_key": f"test_partners_{index}",
                "block_type": "list",
                "component": "generic_list",
                "model_name": "res.partner",
                "config": {"fields": ["display_name"]},
            })
            cls.env["xtd.dashboard.layout"].create({"block_id": block.id, "sequence": 900 + index})

    def test_default_dashboard_blocks_are_available(self):
        blocks = self.env["xtd.dashboard.block"].with_context(active_test=False).search([])
        keys = blocks.mapped("technical_key")

        for key in ("kpi_sales", "kpi_orders", "kpi_purchase_orders", "kpi_invoiced",
                    "sales_chart", "pending_activities", "top_products", "order_status"):
            self.assertIn(key, keys)
        # Ya no hay bloques definidos solo para desactivarlos.
        self.assertNotIn("main_kpis", keys)
        self.assertNotIn("sale_recent_quotes", keys)

    def test_dashboard_service_returns_global_layout_by_default(self):
        layout = self.env["xtd.dashboard.service"].get_dashboard_layout()

        self.assertEqual(layout["mode"], "global")
        self.assertTrue(layout["blocks"])
        if "sale.order" not in self.env:
            return
        self.assertEqual(layout["blocks"][0]["component"], "single_kpi")
        self.assertEqual(layout["blocks"][0]["config"]["kpi_key"], "sales")
        self.assertNotIn("main_kpis", [block["key"] for block in layout["blocks"]])
        self.assertNotIn("sale_recent_quotes", [block["key"] for block in layout["blocks"]])

    def test_user_custom_dashboard_flag_is_stored_in_user_settings(self):
        self.admin.xtd_use_custom_dashboard = True

        self.assertTrue(self.admin.res_users_settings_id.xtd_use_custom_dashboard)
        self.assertTrue(self.admin.xtd_use_custom_dashboard)

    def test_dashboard_service_saves_global_layout_for_admin(self):
        service = self.env["xtd.dashboard.service"]
        layout = service.get_dashboard_layout()
        blocks = list(reversed(layout["blocks"]))

        updated_layout = service.save_dashboard_layout(blocks)

        self.assertEqual(
            [block["block_id"] for block in updated_layout["blocks"]],
            [block["block_id"] for block in blocks],
        )

    def test_dashboard_service_keeps_hidden_flag_when_saving(self):
        service = self.env["xtd.dashboard.service"]
        blocks = service.get_dashboard_layout()["blocks"]
        blocks[0]["config"] = {**blocks[0]["config"], "hidden": True}

        updated_layout = service.save_dashboard_layout(blocks)

        self.assertTrue(updated_layout["blocks"][0]["config"]["hidden"])
        self.assertFalse(updated_layout["blocks"][1]["config"].get("hidden"))

    def test_blocks_can_be_removed_and_added_again(self):
        service = self.env["xtd.dashboard.service"]
        layout = service.get_dashboard_layout()
        removed = layout["blocks"][0]

        layout = service.save_dashboard_layout(layout["blocks"][1:])

        self.assertNotIn(removed["key"], [b["key"] for b in layout["blocks"]])
        offered = next(b for b in layout["available_blocks"] if b["key"] == removed["key"])
        layout = service.save_dashboard_layout(layout["blocks"] + [offered])
        self.assertIn(removed["key"], [b["key"] for b in layout["blocks"]])

    def test_library_block_can_be_added(self):
        service = self.env["xtd.dashboard.service"]
        layout = service.get_dashboard_layout()
        block = self.env.ref("xtendoo_xtd_dashboard.xtd_dashboard_block_kpi_sales")
        library = [b for b in layout["available_blocks"] if b["component"].startswith("generic_")]
        if not library:
            self.skipTest("Ningún módulo de los bloques de biblioteca está instalado")

        layout = service.save_dashboard_layout(layout["blocks"] + [library[0]])

        self.assertIn(library[0]["key"], [b["key"] for b in layout["blocks"]])
        self.assertTrue(block.exists())

    def test_every_library_block_query_is_valid(self):
        """Ahora se pueden añadir: sus campos y dominios tienen que existir."""
        for block in self.env["xtd.dashboard.block"].search([("component", "=like", "generic_%")]):
            if block.model_name not in self.env:
                continue
            config = block.config or {}
            domain = [
                tuple("2026-01-01" if value == "__today__" else value for value in term)
                if isinstance(term, (list, tuple)) else term
                for term in config.get("domain", [])
            ]
            with self.subTest(block=block.technical_key):
                order = f"{config['date_field']} desc" if config.get("date_field") else "id desc"
                self.env[block.model_name].search_read(domain, config.get("fields"), limit=1, order=order)


# sale no es dependencia del módulo: estos tests necesitan el registro completo.
@tagged("post_install", "-at_install")
class TestXtdDashboardSummary(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "sale.order" not in cls.env:
            raise unittest.SkipTest("Se necesita el módulo sale")
        cls.company_1 = cls.env.company
        # Datos propios: el test no depende de lo que haya en la base de datos.
        cls.company_2 = cls.env["res.company"].create({"name": "Xtd Test Company 2"})
        cls.admin = cls.env.ref("base.user_admin")
        cls.admin.company_ids |= cls.company_2
        cls.admin.tz = "UTC"
        # Un cliente sin empresa asignada vale para pedidos de cualquier empresa.
        cls.partner = cls.env["res.partner"].create({"name": "Xtd Test Customer", "company_id": False})
        cls.product = cls.env["product.product"].create({
            "name": "Xtd Test Product",
            "type": "consu",
            "list_price": 1.0,
            "company_id": False,
        })
        cls.service = cls.env["xtd.dashboard.service"]

    def _make_order(self, company, amount, currency=None, state="sale", qty=1, product=None):
        line = {
            "name": "Servicio",
            "product_uom_qty": qty,
            "price_unit": amount,
            "tax_ids": [(5, 0, 0)],
        }
        if product:
            line["product_id"] = product.id
        order = self.env["sale.order"].with_company(company).create({
            "partner_id": self.partner.id,
            "company_id": company.id,
            "date_order": fields.Datetime.now(),
            "order_line": [(0, 0, line)],
        })
        if currency:
            order.currency_id = currency
        order.state = state
        return order

    def _foreign_currency(self, rate=2.0):
        """Una moneda distinta de la de la empresa, con su cotización."""
        company_currency = self.company_1.currency_id
        foreign = self.env["res.currency"].with_context(active_test=False).search(
            [("id", "!=", company_currency.id)], limit=1
        )
        foreign.active = True
        self.env["res.currency.rate"].create({
            "currency_id": foreign.id,
            "company_id": self.company_1.id,
            "name": fields.Date.today() - timedelta(days=1),
            "rate": rate,
        })
        return foreign

    def _summary(self, company_ids):
        service = self.service.with_user(self.admin).with_context(allowed_company_ids=company_ids)
        return service.get_dashboard_summary("month")

    def _service(self):
        return self.service.with_user(self.admin).with_context(allowed_company_ids=[self.company_1.id])

    def test_period_ranges_are_consistent(self):
        for period in ("week", "month", "year"):
            ranges = self.service._period_ranges(period)
            current_start, current_end = ranges["current"]
            previous_start, previous_end = ranges["previous"]
            self.assertEqual(previous_end, current_start)
            self.assertLess(previous_start, previous_end)
            self.assertLess(current_start, current_end)
        self.assertEqual(self.service._period_ranges("week")["current"][0].weekday(), 0)
        self.assertEqual(self.service._period_ranges("month")["current"][0].day, 1)

    def test_summary_only_counts_selected_companies(self):
        base = self._summary([self.company_1.id])["kpis"]["sales"]["value"]
        self._make_order(self.company_1, 100)
        self._make_order(self.company_2, 100)

        only_first = self._summary([self.company_1.id])["kpis"]["sales"]["value"]
        both = self._summary([self.company_1.id, self.company_2.id])["kpis"]["sales"]["value"]

        self.assertEqual(only_first, base + 1)
        self.assertEqual(both, base + 2)

    def test_summary_converts_amounts_to_company_currency(self):
        foreign = self._foreign_currency()
        before = self._summary([self.company_1.id])["kpis"]["sales"]["total"]
        self._make_order(self.company_1, 100, currency=foreign)

        after = self._summary([self.company_1.id])
        self.assertAlmostEqual(after["kpis"]["sales"]["total"] - before, 50.0, places=2)
        self.assertEqual(after["currency"], self.company_1.currency_id.name)

    def test_summary_returns_every_readable_kpi(self):
        summary = self._summary([self.company_1.id])
        service = self.service.with_user(self.admin)
        expected = {
            key for key, spec in service._KPI_SPECS.items()
            if spec["model"] in self.env and service.env[spec["model"]].has_access("read")
        }
        self.assertEqual(set(summary["kpis"]), expected)
        self.assertEqual(set(summary["recent"]), expected)
        self.assertEqual(set(summary["can_create"]), expected)

    def test_previous_period_is_compared_up_to_the_same_day(self):
        cases = {
            # hoy: (periodo, fin excluido del tramo anterior)
            date(2026, 3, 10): ("month", date(2026, 2, 11)),
            date(2026, 3, 31): ("month", date(2026, 3, 1)),  # febrero es más corto
            date(2026, 12, 29): ("month", date(2026, 11, 30)),
            date(2026, 12, 30): ("year", date(2025, 12, 31)),
        }
        for today, (period, expected_end) in cases.items():
            with self.subTest(today=today), patch.object(fields.Date, "context_today", return_value=today):
                ranges = self.service._period_ranges(period)
                self.assertEqual(ranges["previous_to_date"][0], ranges["previous"][0])
                self.assertEqual(ranges["previous_to_date"][1], expected_end)

    def test_invoiced_subtracts_credit_notes(self):
        if "account.move" not in self.env or not self.env["account.journal"].search(
                [("type", "=", "sale"), ("company_id", "=", self.company_1.id)], limit=1):
            self.skipTest("Se necesita contabilidad con diario de ventas")
        before = self._summary([self.company_1.id])["kpis"]["invoiced"]
        for move_type, amount in (("out_invoice", 1000), ("out_refund", 300)):
            self.env["account.move"].create({
                "move_type": move_type,
                "partner_id": self.partner.id,
                "invoice_date": fields.Date.today(),
                "invoice_line_ids": [(0, 0, {
                    "name": "Servicio", "quantity": 1, "price_unit": amount, "tax_ids": [(5, 0, 0)],
                })],
            }).action_post()

        after = self._summary([self.company_1.id])

        self.assertAlmostEqual(after["kpis"]["invoiced"]["total"] - before["total"], 700.0, places=2)
        # El abono resta importe pero no cuenta como factura emitida.
        self.assertEqual(after["kpis"]["invoiced"]["value"] - before["value"], 1)

    # ------------------------------------------------------------------
    # Gráfico "Presupuestos vs Pedidos"
    # ------------------------------------------------------------------
    def test_sales_chart_counts_quotations_and_orders_per_day(self):
        service = self._service()
        today = fields.Date.today().strftime("%Y-%m-%d")
        before = service.get_sales_chart("month")
        self._make_order(self.company_1, 10)
        self._make_order(self.company_1, 10)
        self._make_order(self.company_1, 10, state="draft")
        self._make_order(self.company_1, 10, state="sent")
        self._make_order(self.company_1, 10, state="cancel")

        after = service.get_sales_chart("month")

        self.assertEqual(after["orders"].get(today, 0) - before["orders"].get(today, 0), 2)
        # Los cancelados no cuentan; borradores y enviados sí son presupuestos.
        self.assertEqual(after["quotations"].get(today, 0) - before["quotations"].get(today, 0), 2)

    def test_sales_chart_year_groups_by_month(self):
        service = self._service()
        month = fields.Date.today().strftime("%Y-%m")
        before = service.get_sales_chart("year")
        self._make_order(self.company_1, 10)

        after = service.get_sales_chart("year")

        self.assertEqual(after["orders"].get(month, 0) - before["orders"].get(month, 0), 1)
        self.assertTrue(all(len(key) == 7 for key in after["orders"]))

    def test_sales_chart_aggregates_in_database_without_row_limit(self):
        """El cliente pedía hasta 10.000 pedidos y los contaba: con más salían
        cifras falsas. Ahora se agrupa en base de datos, sin límite de filas."""
        service = self._service()
        today = fields.Date.today().strftime("%Y-%m-%d")
        before = service.get_sales_chart("month")["orders"].get(today, 0)
        orders = self.env["sale.order"]
        for _index in range(3):
            orders |= self._make_order(self.company_1, 1)

        counted = service.get_sales_chart("month")["orders"].get(today, 0)

        self.assertEqual(counted - before, len(orders))
        self.assertNotIn("limit", inspect.getsource(type(service).get_sales_chart))

    def test_sales_chart_respects_access_rights(self):
        user = new_test_user(self.env, login="xtd_chart_nosale", groups="base.group_user")

        result = self.service.with_user(user).get_sales_chart("month")

        # Un interno sin acceso a ventas no recibe cifras de pedidos.
        self.assertEqual(set(result), {"quotations", "orders"})
        if not self.env["sale.order"].with_user(user).has_access("read"):
            self.assertEqual(result, {"quotations": {}, "orders": {}})

    # ------------------------------------------------------------------
    # Top de productos
    # ------------------------------------------------------------------
    def test_top_products_ranks_by_units(self):
        self._make_order(self.company_1, 1, qty=500000, product=self.product)

        top = self._service().get_top_products("month", 5)

        self.assertEqual(top[0]["id"], self.product.id)
        self.assertEqual(top[0]["qty"], 500000)
        self.assertLessEqual(len(top), 5)
        quantities = [item["qty"] for item in top]
        self.assertEqual(quantities, sorted(quantities, reverse=True))

    def test_top_products_converts_currencies(self):
        """Antes se sumaban importes de monedas distintas tal cual."""
        foreign = self._foreign_currency(rate=2.0)
        self._make_order(self.company_1, 1, qty=500000, product=self.product)
        self._make_order(self.company_1, 1, qty=500000, product=self.product, currency=foreign)

        top = self._service().get_top_products("month", 5)

        entry = next(item for item in top if item["id"] == self.product.id)
        # 500.000 en moneda de la empresa + 500.000 en la otra moneda a tipo 2 = 750.000.
        self.assertAlmostEqual(entry["amount"], 750000.0, places=2)
        self.assertEqual(entry["qty"], 1000000)

    def test_top_products_ignores_quotations_and_cancelled_orders(self):
        self._make_order(self.company_1, 1, qty=900000, product=self.product, state="draft")
        self._make_order(self.company_1, 1, qty=900000, product=self.product, state="cancel")

        top = self._service().get_top_products("month", 5)

        self.assertNotIn(self.product.id, [item["id"] for item in top])

    def test_top_products_respects_limit_and_is_safe_with_bad_input(self):
        service = self._service()

        self.assertLessEqual(len(service.get_top_products("month", 2)), 2)
        self.assertLessEqual(len(service.get_top_products("month", -3)), 5)
        self.assertIsInstance(service.get_top_products("nonsense", None), list)
