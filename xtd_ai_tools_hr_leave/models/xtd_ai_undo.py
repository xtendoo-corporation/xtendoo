from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_hr_leave(self, leave):
        if leave.employee_id.user_id != self.env.user:
            return self.env._("La ausencia no es tuya.")
        if leave.state != "confirm":
            return self.env._("La solicitud ya se ha tramitado.")
        return None
