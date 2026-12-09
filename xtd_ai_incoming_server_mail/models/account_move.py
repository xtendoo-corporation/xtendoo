from odoo import api, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        server = self.env["fetchmail.server"]._xtd_ai_incoming_server()
        custom_values = dict(custom_values or {})
        if server and server.xtd_move_type and "move_type" not in custom_values:
            # fetchmail gives no custom values: without it Odoo makes an entry
            custom_values["move_type"] = server.xtd_move_type
            if server.xtd_journal_id:
                custom_values["journal_id"] = server.xtd_journal_id.id
                custom_values["company_id"] = server.xtd_journal_id.company_id.id
        move = super().message_new(msg_dict, custom_values=custom_values)
        if server and server.xtd_ai_enabled:
            server._xtd_ai_incoming_enqueue(move)
        return move

    def _xtd_ai_incoming_prompt(self):
        self.ensure_one()
        if self.move_type != "in_invoice":
            return super()._xtd_ai_incoming_prompt()
        return self.env._(
            "Ha llegado por correo la factura de proveedor en borrador %(name)s "
            "(move_id %(id)s) con su PDF adjunto. Léelo con get_record_attachments "
            "y rellena esa factura con fill_vendor_bill (proveedor, referencia, "
            "fechas y líneas). Si no encuentras al proveedor, créalo.",
            name=self.display_name,
            id=self.id,
        )

    def _xtd_ai_incoming_autoapply_tools(self):
        if self.move_type == "in_invoice" and self.state == "draft":
            return {"fill_vendor_bill"}
        return super()._xtd_ai_incoming_autoapply_tools()

    def _xtd_ai_incoming_matches(self, action):
        if action.tool_name == "fill_vendor_bill":
            return (action.arguments or {}).get("move_id") == self.id
        return super()._xtd_ai_incoming_matches(action)
