from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_stock_warehouse_orderpoint(self, orderpoint):
        if not orderpoint.active:
            return self.env._("La regla de reabastecimiento ya está archivada.")
        return None
