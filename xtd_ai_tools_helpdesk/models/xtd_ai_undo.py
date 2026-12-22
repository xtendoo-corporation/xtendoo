from odoo import models
from odoo.exceptions import AccessError


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_mode(self, record):
        # only helpdesk managers delete tickets: the rest archive them
        mode = super()._xtd_ai_undo_mode(record)
        if mode or record._name != "helpdesk.ticket":
            return mode
        try:
            record.check_access("write")
        except AccessError:
            return None
        return "archive"

    def _xtd_ai_undo_reason_helpdesk_ticket(self, ticket):
        if not ticket.active:
            return self.env._("El ticket ya está archivado.")
        if ticket.closed:
            return self.env._("El ticket ya está cerrado.")
        return None
