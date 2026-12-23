from odoo import api, fields, models

# what XempIA needs to fill vendor bills, granted only when the task is enabled
MAIL_BILL_GROUPS = ("account.group_account_invoice",)


class ResCompany(models.Model):
    _inherit = "res.company"

    xtd_ai_mail_bills = fields.Boolean(
        string="Rellenar facturas que llegan al correo automáticamente",
        help="Las facturas de proveedor que entran por el alias del diario de "
        "compras las rellena XempIA. Quedan siempre en borrador.",
    )
    xtd_ai_mail_bills_daily_limit = fields.Integer(
        string="Facturas al día como máximo",
        default=50,
        help="Facturas que XempIA intenta rellenar en 24 horas. 0: sin límite.",
    )
    xtd_ai_mail_bills_user_id = fields.Many2one(
        "res.users",
        string="Avisar a",
        domain="[('share', '=', False)]",
        help="Recibe la actividad cuando una factura no se puede rellenar. Si se "
        "deja vacío, quien activa la casilla.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies.filtered("xtd_ai_mail_bills")._xtd_ai_mail_bills_enabled()
        return companies

    def write(self, vals):
        res = super().write(vals)
        if vals.get("xtd_ai_mail_bills"):
            self._xtd_ai_mail_bills_enabled()
        return res

    def _xtd_ai_mail_bills_enabled(self):
        for company in self:
            self.env["res.users"]._xtd_ai_automation_grant(company, MAIL_BILL_GROUPS)
            if not company.xtd_ai_mail_bills_user_id and not self.env.su:
                company.sudo().xtd_ai_mail_bills_user_id = self.env.user

    def _xtd_ai_auto_digitizes_bills(self):
        """Enterprise digitization already fills every bill: do not do it twice."""
        self.ensure_one()
        name = "extract_in_invoice_digitalization_mode"
        return name in self._fields and self[name] == "auto_send"
