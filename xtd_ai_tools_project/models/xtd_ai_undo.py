from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_undo_reason_project_tags(self, tag):
        return self._xtd_ai_undo_reason_tag(
            tag, [("project.task", "tag_ids"), ("project.project", "tag_ids")]
        )

    def _xtd_ai_undo_reason_project_project(self, project):
        if not project.active:
            return self.env._("El proyecto ya está archivado.")
        if project.with_context(active_test=False).task_ids:
            return self.env._("El proyecto ya tiene tareas.")
        return None
