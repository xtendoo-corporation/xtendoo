# -*- coding: utf-8 -*-

from odoo import fields, models


class ResUsersSettings(models.Model):
    _inherit = "res.users.settings"

    xtd_use_custom_dashboard = fields.Boolean(
        string="Use Custom Xtd Dashboard",
    )
