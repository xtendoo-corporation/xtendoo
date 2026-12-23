from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    xtd_ai_mail_bills = fields.Boolean(
        related="company_id.xtd_ai_mail_bills", readonly=False
    )
    xtd_ai_mail_bills_daily_limit = fields.Integer(
        related="company_id.xtd_ai_mail_bills_daily_limit", readonly=False
    )
    xtd_ai_mail_bills_user_id = fields.Many2one(
        related="company_id.xtd_ai_mail_bills_user_id", readonly=False
    )
    xtd_ai_mail_bills_alias = fields.Char(compute="_compute_xtd_ai_mail_bills_info")
    xtd_ai_mail_bills_digitized = fields.Boolean(
        compute="_compute_xtd_ai_mail_bills_info"
    )

    @api.depends("company_id")
    def _compute_xtd_ai_mail_bills_info(self):
        for settings in self:
            journals = self.env["account.journal"].search(
                [
                    ("type", "=", "purchase"),
                    ("company_id", "=", settings.company_id.id),
                ]
            )
            settings.xtd_ai_mail_bills_alias = ", ".join(
                email for email in journals.mapped("alias_email") if email
            )
            settings.xtd_ai_mail_bills_digitized = (
                settings.company_id._xtd_ai_auto_digitizes_bills()
            )
