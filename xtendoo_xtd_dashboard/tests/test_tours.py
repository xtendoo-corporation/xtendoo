# -*- coding: utf-8 -*-

import odoo.tests
from odoo.tests import new_test_user

LOGIN = "xtd_dashboard_tour"


@odoo.tests.tagged("post_install", "-at_install")
class TestXtdDashboardTour(odoo.tests.HttpCase):
    def test_xtd_dashboard_tour(self):
        if "sale.order" not in self.env:
            self.skipTest("El tour edita varios bloques: se necesita el módulo sale")
        # start_tour inicia sesión con login == contraseña. Con ventas, para que
        # haya tarjetas que mover.
        new_test_user(
            self.env, login=LOGIN, password=LOGIN,
            groups="base.group_user,base.group_system,sales_team.group_sale_manager",
        )
        self.start_tour(
            "/odoo/action-xtendoo_xtd_dashboard.action_xtd_dashboard",
            "xtd_dashboard_tour",
            login=LOGIN,
        )
