from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_mrp_production(self, production):
        if production.state != "draft":
            return self.env._("La orden ya no está en borrador.")
        return None
