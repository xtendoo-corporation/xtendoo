from odoo import models


class XtdAiUndo(models.AbstractModel):
    _inherit = "xtd.ai.undo"

    def _xtd_ai_has_guests(self, event):
        """Guests other than the organizer (they got an invitation)."""
        return bool(event.partner_ids - event.user_id.partner_id)

    def _xtd_ai_undo_reason_calendar_event(self, event):
        if not event.active or event.recurrency:
            return self.env._("El evento ya no es un borrador intacto.")
        if self._xtd_ai_has_guests(event):
            return self.env._(
                "El evento tiene invitados que ya recibieron el aviso: "
                "bórralo tú para que reciban la cancelación."
            )
        return None

    def _xtd_ai_undo_edit_reason_calendar_event(self, event):
        # undoing a time change would send the guests another update
        if self._xtd_ai_has_guests(event):
            return self.env._(
                "El evento tiene invitados: deshacer el cambio les enviaría otro aviso."
            )
        return None
