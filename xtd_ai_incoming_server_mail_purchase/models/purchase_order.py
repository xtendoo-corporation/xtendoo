from odoo import api, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """Draft RFQ from an incoming mail. Odoo cannot create an order without a
        vendor, so it starts with a provisional one (the sender if it is a known
        outside contact, else the company itself) that the agent replaces with the
        vendor of the document. The subject never becomes the order number."""
        server = self.env["fetchmail.server"]._xtd_ai_incoming_server()
        custom_values = dict(custom_values or {})
        company = server.xtd_purchase_company_id if server else self.env.company
        company = company or self.env.company
        self = self.with_company(company)  # noqa: PLW0642
        custom_values.setdefault("company_id", company.id)
        if "partner_id" not in custom_values:
            partner = self._xtd_incoming_vendor(msg_dict, company)
            custom_values["partner_id"] = partner.id
            custom_values.setdefault(
                "fiscal_position_id",
                self.env["account.fiscal.position"]._get_fiscal_position(partner).id,
            )
            custom_values.setdefault(
                "payment_term_id", partner.property_supplier_payment_term_id.id
            )
        # purchase only numbers an order named _("New") in ITS translation (e.g.
        # «Nuevo»), so a placeholder from here is kept as is: take the number here
        if not custom_values.get("name"):
            custom_values["name"] = (
                self.env["ir.sequence"].next_by_code("purchase.order") or "/"
            )
        order = super().message_new(msg_dict, custom_values=custom_values)
        if server and server.xtd_ai_enabled:
            server._xtd_ai_incoming_enqueue(order)
        return order

    @api.model
    def _xtd_incoming_vendor(self, msg_dict, company):
        """Provisional vendor: the sender when it is a known outside contact (not an
        internal user nor one of our companies: a forwarded mail comes from a
        colleague), else the company."""
        email_from = msg_dict.get("email_from")
        found = (
            self._mail_find_partner_from_emails([email_from], force_create=False)
            if email_from
            else []
        )
        partner = found[0] if found else self.env["res.partner"]
        internal = partner.user_ids.filtered(lambda u: not u.share)
        # sudo: only whether the contact is one of our own companies
        own = (
            self.env["res.company"]
            .sudo()
            .search_count([("partner_id", "=", partner.id)])
        )
        if partner and not internal and not own:
            return partner
        return company.partner_id

    def _xtd_ai_incoming_prompt(self):
        self.ensure_one()
        if self.state != "draft":
            return super()._xtd_ai_incoming_prompt()
        return self.env._(
            "Ha llegado por correo el pedido de compra en borrador %(name)s "
            "(order_id %(id)s) con el documento del proveedor adjunto (presupuesto, "
            "proforma o pedido). Léelo con get_record_attachments, busca el "
            "proveedor con search_partners y los productos con search_products, y "
            "rellena ese pedido con fill_purchase_order (proveedor del documento, "
            "referencia, fecha prevista y líneas). El proveedor actual es "
            "provisional. Si el proveedor no existe, créalo con new_partner; si un "
            "producto no existe, deja la línea sin producto (no lo inventes).",
            name=self.display_name,
            id=self.id,
        )

    def _xtd_ai_incoming_autoapply_tools(self):
        if self.state == "draft":
            return {"fill_purchase_order"}
        return super()._xtd_ai_incoming_autoapply_tools()

    def _xtd_ai_incoming_matches(self, action):
        if action.tool_name == "fill_purchase_order":
            return (action.arguments or {}).get("order_id") == self.id
        return super()._xtd_ai_incoming_matches(action)
