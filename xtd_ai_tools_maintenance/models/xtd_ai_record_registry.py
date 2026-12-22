from odoo import api, models


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["maintenance.request"] = {
            "label": self.env._("petición de mantenimiento"),
            "skill": "mantenimiento",
            "create": True,
            "update": False,
            "create_class": "create_draft",
            "undo_create": True,
            "fields": {
                "name": {"label": self.env._("Asunto"), "risk": "low", "required": True},
                "description": {"label": self.env._("Descripción"), "risk": "low"},
                "equipment_id": {"label": self.env._("Equipo"), "risk": "low"},
                "maintenance_type": {"label": self.env._("Tipo"), "risk": "low"},
                "priority": {"label": self.env._("Prioridad"), "risk": "low"},
                "schedule_date": {
                    "label": self.env._("Fecha prevista"),
                    "risk": "low",
                },
                "user_id": {"risk": "forbidden"},
                "stage_id": {"risk": "forbidden"},
                "maintenance_team_id": {"risk": "forbidden"},
                "owner_user_id": {"risk": "forbidden"},
            },
        }
        return specs
