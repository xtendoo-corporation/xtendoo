from odoo import api, fields, models


class FetchmailServer(models.Model):
    _inherit = "fetchmail.server"

    xtd_purchase_company_id = fields.Many2one(
        "res.company",
        string="Compañía del pedido",
        help="Compañía en la que se crean los pedidos de compra de este buzón. "
        "Si se deja vacía, la del usuario que procesa el correo.",
    )
    xtd_is_purchase = fields.Boolean(compute="_compute_xtd_is_purchase")

    @api.depends("object_id")
    def _compute_xtd_is_purchase(self):
        for server in self:
            server.xtd_is_purchase = server.object_id.model == "purchase.order"
