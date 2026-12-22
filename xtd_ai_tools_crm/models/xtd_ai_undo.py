from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_crm_tag(self, tag):
        return self._xtd_ai_undo_reason_tag(tag, [("crm.lead", "tag_ids")])
