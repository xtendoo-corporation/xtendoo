from odoo import api, fields, models

# what XempIA needs to fill purchase orders, granted only when the task is enabled
MAIL_PO_GROUPS = ("purchase.group_purchase_user",)


class ResCompany(models.Model):
    _inherit = "res.company"

    xtd_ai_mail_po = fields.Boolean(
        string="Rellenar presupuestos que llegan al correo automáticamente",
        help="Los documentos de proveedor que entran por el alias de compras crean "
        "una solicitud de presupuesto que rellena XempIA. Queda siempre en "
        "borrador.",
    )
    xtd_ai_mail_po_daily_limit = fields.Integer(
        string="Presupuestos al día como máximo",
        default=50,
        help="Documentos que XempIA intenta rellenar en 24 horas. 0: sin límite.",
    )
    xtd_ai_mail_po_user_id = fields.Many2one(
        "res.users",
        string="Avisar de presupuestos a",
        domain="[('share', '=', False)]",
        help="Recibe la actividad cuando hay que revisar una solicitud. Si se deja "
        "vacío, quien activa la casilla.",
    )
    # Odoo has no mail alias for purchase orders: one per company
    xtd_ai_mail_po_alias_id = fields.Many2one(
        "mail.alias", string="Alias de compras", copy=False, ondelete="set null"
    )
    xtd_ai_mail_po_alias_name = fields.Char(
        string="Alias para presupuestos",
        compute="_compute_xtd_ai_mail_po_alias_name",
        inverse="_inverse_xtd_ai_mail_po_alias_name",
    )

    @api.depends("xtd_ai_mail_po_alias_id.alias_name")
    def _compute_xtd_ai_mail_po_alias_name(self):
        for company in self:
            company.xtd_ai_mail_po_alias_name = (
                company.sudo().xtd_ai_mail_po_alias_id.alias_name
            )

    def _inverse_xtd_ai_mail_po_alias_name(self):
        for company in self:
            name = (company.xtd_ai_mail_po_alias_name or "").strip()
            alias = company.sudo().xtd_ai_mail_po_alias_id
            if not name:
                alias.unlink()
            elif alias:
                alias.alias_name = name
            else:
                company.sudo().xtd_ai_mail_po_alias_id = (
                    self.env["mail.alias"]
                    .sudo()
                    .create(
                        {
                            "alias_name": name,
                            "alias_domain_id": company.alias_domain_id.id,
                            "alias_model_id": self.env["ir.model"]
                            ._get("purchase.order")
                            .id,
                            "alias_defaults": repr(
                                {
                                    "company_id": company.id,
                                    "xtd_ai_mail_po_state": "pending",
                                }
                            ),
                            "alias_contact": "everyone",
                        }
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies.filtered("xtd_ai_mail_po")._xtd_ai_mail_po_enabled()
        return companies

    def write(self, vals):
        res = super().write(vals)
        if vals.get("xtd_ai_mail_po"):
            self._xtd_ai_mail_po_enabled()
        return res

    def _xtd_ai_mail_po_enabled(self):
        for company in self:
            self.env["res.users"]._xtd_ai_automation_grant(company, MAIL_PO_GROUPS)
            if not company.xtd_ai_mail_po_user_id and not self.env.su:
                company.sudo().xtd_ai_mail_po_user_id = self.env.user
