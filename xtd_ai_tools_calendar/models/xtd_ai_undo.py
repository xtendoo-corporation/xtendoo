from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_has_guests(self, event):
        """Guests other than the organizer."""
        return bool(event.partner_ids - event.user_id.partner_id)

    def _xtd_ai_undo_reason_calendar_event(self, event):
        if not event.active or event.recurrency:
            return self.env._("El evento ya no es un borrador intacto.")
        if self._xtd_ai_has_guests(event):
            return self.env._(
                "El evento tiene invitados: bórralo tú desde el calendario, por si "
                "ya les has enviado la invitación."
            )
        return None

    def _xtd_ai_undo_edit_reason_calendar_event(self, event, edit):
        # outside the run Odoo would email the guests about the change
        if self._xtd_ai_has_guests(event):
            return self.env._(
                "El evento tiene invitados: deshacer el cambio les enviaría un aviso."
            )
        return None
