from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_maintenance_request(self, request):
        if request.archive:
            return self.env._("La petición ya está archivada.")
        if request.stage_id.done:
            return self.env._("La petición ya está terminada.")
        return None
