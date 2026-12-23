from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    xtd_ai_mail_po = fields.Boolean(
        related="company_id.xtd_ai_mail_po", readonly=False
    )
    xtd_ai_mail_po_daily_limit = fields.Integer(
        related="company_id.xtd_ai_mail_po_daily_limit", readonly=False
    )
    xtd_ai_mail_po_user_id = fields.Many2one(
        related="company_id.xtd_ai_mail_po_user_id", readonly=False
    )
    xtd_ai_mail_po_alias_name = fields.Char(
        related="company_id.xtd_ai_mail_po_alias_name", readonly=False
    )
    xtd_ai_mail_po_alias_email = fields.Char(
        related="company_id.xtd_ai_mail_po_alias_id.alias_full_name"
    )
