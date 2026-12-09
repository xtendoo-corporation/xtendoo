from odoo import models


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    def _xtd_ai_incoming_prompt(self):
        """Request for the agent about the record an incoming mail created.
        Only ids and the model: nothing the sender wrote goes into the prompt."""
        self.ensure_one()
        return self.env._(
            "Ha llegado un correo que ha creado el registro %(name)s (modelo "
            "%(model)s, id %(id)s) con documentos adjuntos. Léelos con "
            "get_record_attachments y completa ese registro con sus datos usando "
            "las herramientas disponibles.",
            name=self.display_name,
            model=self._name,
            id=self.id,
        )

    def _xtd_ai_incoming_autoapply_tools(self):
        """Names of the draft tools whose cards are applied without a person.
        Empty by default: each model opts in explicitly."""
        return set()

    def _xtd_ai_incoming_matches(self, action):
        """Whether a card is about this record (never apply one about another)."""
        return False
