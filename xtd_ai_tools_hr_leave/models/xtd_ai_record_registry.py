from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["hr.leave"] = {
            "label": self.env._("solicitud de ausencia"),
            "skill": "ausencias",
            "create": True,
            "update": False,
            # hr.leave has no draft: creating it sends the request to the
            # approver, so it is always a card
            "create_class": "confirm",
            "undo_create": True,
            "check": "_xtd_ai_check_leave",
            "defaults": "_xtd_ai_defaults_leave",
            "effects": "_xtd_ai_effects_leave",
            "fields": {
                "holiday_status_id": {
                    "label": self.env._("Tipo de ausencia"),
                    "risk": "low",
                    "required": True,
                    # «no validation» types are approved on creation
                    "domain": [("leave_validation_type", "!=", "no_validation")],
                },
                "request_date_from": {
                    "label": self.env._("Desde"),
                    "risk": "low",
                    "required": True,
                },
                "request_date_to": {
                    "label": self.env._("Hasta"),
                    "risk": "low",
                    "required": True,
                },
                "name": {"label": self.env._("Motivo"), "risk": "low"},
                # only ever the user's own employee (see the defaults)
                "employee_id": {"risk": "forbidden"},
                "state": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_check_leave(self, leave, vals):
        if None in vals.values():
            return  # only the field names: nothing to compare yet
        if not self.env.user.employee_id:
            raise XtdAiToolError(
                "validation",
                self.env._("Tu usuario no tiene ficha de empleado en esta compañía."),
            )
        if vals.get("request_date_to") < vals.get("request_date_from"):
            raise XtdAiToolError(
                "validation",
                self.env._("La fecha final es anterior a la inicial."),
            )

    @api.model
    def _xtd_ai_defaults_leave(self, vals):
        return {"employee_id": self.env.user.employee_id.id}

    @api.model
    def _xtd_ai_effects_leave(self, leave, vals):
        return [
            self.env._(
                "Se presenta la solicitud a tu nombre y queda pendiente de que la "
                "apruebe tu responsable."
            )
        ]
