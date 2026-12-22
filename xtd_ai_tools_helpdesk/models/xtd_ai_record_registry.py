from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["helpdesk.ticket"] = {
            "label": self.env._("ticket de soporte"),
            "skill": "soporte",
            "create": True,
            "update": True,
            "create_class": "create_draft",
            "undo_create": True,
            "domain": [("closed", "=", False)],
            "check": "_xtd_ai_check_ticket",
            "op_class": "_xtd_ai_op_class_ticket",
            "external": "_xtd_ai_external_ticket",
            "fields": {
                "name": {"label": self.env._("Asunto"), "risk": "low", "required": True},
                "description": {
                    "label": self.env._("Descripción"),
                    "risk": "low",
                    "required": True,
                },
                "team_id": {
                    "label": self.env._("Equipo"),
                    "risk": "low",
                    "update": False,
                },
                "partner_id": {
                    "label": self.env._("Cliente"),
                    "risk": "low",
                    "update": False,
                },
                "category_id": {"label": self.env._("Categoría"), "risk": "low"},
                "priority": {"label": self.env._("Prioridad"), "risk": "low"},
                "tag_ids": {"label": self.env._("Etiquetas"), "risk": "low"},
                "stage_id": {
                    "label": self.env._("Etapa"),
                    "risk": "low",
                    "create": False,
                    "domain_record": "_xtd_ai_domain_ticket_stage",
                },
                "user_id": {"risk": "forbidden"},
                "channel_id": {"risk": "forbidden"},
                "partner_email": {"risk": "forbidden"},
                "partner_name": {"risk": "forbidden"},
                "number": {"risk": "forbidden"},
                "active": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_check_ticket(self, ticket, vals):
        stage_id = vals.get("stage_id")
        if not stage_id:
            return
        if self.env["helpdesk.ticket.stage"].browse(stage_id).mail_template_id:
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "Esa etapa envía un correo al cliente: que la cambie el usuario."
                ),
            )

    @api.model
    def _xtd_ai_op_class_ticket(self, ticket, vals):
        return "transition_internal" if "stage_id" in vals else None

    @api.model
    def _xtd_ai_domain_ticket_stage(self, ticket):
        if not ticket or not ticket.team_id:
            return [("team_ids", "=", False)]
        return ["|", ("team_ids", "=", False), ("team_ids", "in", ticket.team_id.ids)]

    @api.model
    def _xtd_ai_external_ticket(self, ticket):
        if ticket.create_uid.share:
            return True
        return any(
            m.message_type == "email"
            or (
                m.message_type == "comment"
                and m.author_id
                and not any(not u.share for u in m.author_id.user_ids)
            )
            for m in ticket.message_ids
        )
