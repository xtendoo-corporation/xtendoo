from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_stock_warehouse_orderpoint(self, orderpoint):
        if not orderpoint.active:
            return self.env._("La regla de reabastecimiento ya está archivada.")
        return None

    def _xtd_ai_undo_edit_reason_stock_quant(self, quant, edit):
        # writing back the old value would mark the quant as «counted» (often
        # with 0) and a later «Aplicar todo» would empty it
        return self.env._("Un recuento se borra en XTD con el botón «Borrar».")
