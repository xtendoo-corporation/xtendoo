from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_product_pricelist_item(self, item):
        return None  # untouched and recent (base checks): nothing references it
