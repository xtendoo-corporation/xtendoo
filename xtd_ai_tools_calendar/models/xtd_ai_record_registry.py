from datetime import timedelta

from odoo import api, models

from odoo.addons.xtd_ai.tools.errors import XtdAiToolError

# Fields whose change shows up in the guests' calendars
_GUEST_FIELDS = {"name", "start", "stop", "allday", "location"}


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_record_specs(self):
        specs = super()._xtd_ai_record_specs()
        specs["calendar.event"] = {
            "label": self.env._("evento de calendario"),
            "skill": "calendario",
            "create": True,
            "update": True,
            "create_class": "create_draft",
            "undo_create": True,
            # own events: the user is the organizer
            "domain": "_xtd_ai_domain_own_events",
            "defaults": "_xtd_ai_defaults_calendar_event",
            "check": "_xtd_ai_check_calendar_event",
            "op_class": "_xtd_ai_op_class_calendar_event",
            "effects": "_xtd_ai_effects_calendar_event",
            "fields": {
                "name": {
                    "label": self.env._("Título"),
                    "risk": "low",
                    "required": True,
                },
                "start": {
                    "label": self.env._("Inicio"),
                    "risk": "low",
                    "required": True,
                },
                "stop": {"label": self.env._("Fin"), "risk": "low"},
                "allday": {"label": self.env._("Todo el día"), "risk": "low"},
                "location": {"label": self.env._("Lugar"), "risk": "low"},
                "description": {"label": self.env._("Descripción"), "risk": "low"},
                # always a card; no invitation is emailed (calendar_event.py)
                "partner_ids": {
                    "label": self.env._("Asistentes"),
                    "risk": "low",
                    "op_class": "confirm",
                    "domain": [("active", "=", True)],
                },
                "user_id": {"risk": "forbidden"},
                "recurrency": {"risk": "forbidden"},
                "rrule": {"risk": "forbidden"},
                "recurrence_id": {"risk": "forbidden"},
                "attendee_ids": {"risk": "forbidden"},
                "videocall_location": {"risk": "forbidden"},
                "alarm_ids": {"risk": "forbidden"},
                "privacy": {"risk": "forbidden"},
                "res_model_id": {"risk": "forbidden"},
                "res_id": {"risk": "forbidden"},
                "active": {"risk": "forbidden"},
            },
        }
        return specs

    @api.model
    def _xtd_ai_domain_own_events(self, model):
        return [("user_id", "=", self.env.uid), ("recurrency", "=", False)]

    @api.model
    def _xtd_ai_defaults_calendar_event(self, vals):
        defaults = {"user_id": self.env.uid}
        if vals.get("start") and not vals.get("stop"):
            # Odoo's default end is «now + 1 h», which may precede the start
            defaults["stop"] = vals["start"] + timedelta(hours=1)
        partners = set()
        for command in vals.get("partner_ids") or []:
            partners.update(command[2] if command[0] == 6 else [])
        # the organizer is always a guest of their own event
        if partners:
            defaults["partner_ids"] = [
                (6, 0, sorted(partners | {self.env.user.partner_id.id}))
            ]
        return defaults

    @api.model
    def _xtd_ai_check_calendar_event(self, event, vals):
        if None in vals.values():
            return
        start = vals.get("start") or event.start
        stop = vals.get("stop") or (event.stop if event else None)
        if self._xtd_ai_guests_of(event, vals) and self._xtd_ai_calendar_synced():
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "El calendario del usuario está sincronizado con Google u Outlook, "
                    "que avisarían por correo a los invitados: que cree o cambie él "
                    "el evento con invitados desde el calendario."
                ),
            )
        if start and stop and stop < start:
            raise XtdAiToolError(
                "validation", self.env._("El fin no puede ser anterior al inicio.")
            )
        if event and event.recurrency:
            raise XtdAiToolError(
                "forbidden",
                self.env._("Los eventos recurrentes no se modifican desde el agente."),
            )

    @api.model
    def _xtd_ai_guests_of(self, event, vals):
        """Guests (besides the organizer) whose calendar shows the change."""
        organizer = self.env.user.partner_id
        guests = set(
            vals.get("partner_ids")
            and self._xtd_ai_command_ids(vals["partner_ids"])
            or []
        )
        if event:
            guests |= set(event.partner_ids.ids)
        guests.discard(organizer.id)
        return guests

    @api.model
    def _xtd_ai_command_ids(self, commands):
        ids = set()
        for command in commands:
            if command[0] == 6:
                ids.update(command[2])
        return ids

    @api.model
    def _xtd_ai_op_class_calendar_event(self, event, vals):
        """Adding guests, or changing the time, title or place of an event that
        has them, shows up in other people's calendars: always a card. (Odoo's
        invitation email is suppressed inside an AI run, see calendar_event.py.)"""
        if None in vals.values():
            return None
        guests = self._xtd_ai_guests_of(event, vals)
        if guests and (set(vals) & (_GUEST_FIELDS | {"partner_ids"})):
            return "confirm"
        return None

    @api.model
    def _xtd_ai_effects_calendar_event(self, event, vals):
        guests = self._xtd_ai_guests_of(event, vals)
        if not guests:
            return []
        names = self.env["res.partner"].browse(sorted(guests)).mapped("name")
        return [
            self.env._(
                "Invitados del evento: %s. No se les envía ningún correo: la "
                "invitación o el aviso lo mandas tú desde el evento.",
                ", ".join(names),
            )
        ]
