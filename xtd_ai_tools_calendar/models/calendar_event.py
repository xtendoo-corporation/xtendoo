from odoo import api, models


class CalendarEvent(models.Model):
    _inherit = "calendar.event"

    def _xtd_ai_quiet(self):
        """Inside an AI run guests are added but never emailed: the agent does
        not send email (red line); the user sends the invitation from the event."""
        if self.env.context.get("xtd_ai_run"):
            return self.with_context(no_mail_to_attendees=True)
        return self

    @api.model_create_multi
    def create(self, vals_list):
        return super(CalendarEvent, self._xtd_ai_quiet()).create(vals_list)

    def write(self, vals):
        return super(CalendarEvent, self._xtd_ai_quiet()).write(vals)
