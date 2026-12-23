from odoo import api, models

SERVER_KEY = "xtd_fetchmail_server_id"


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    @api.model
    def message_process(self, model, message, custom_values=None, **kwargs):
        """Keep the server of the mail in a key that survives ``sudo()``: when the
        sender is an internal user, the gateway runs ``message_new`` as that user
        in sudo, and Odoo drops every ``default_*`` key from the context, so
        ``default_fetchmail_server_id`` is lost."""
        server_id = self.env.context.get("default_fetchmail_server_id")
        if server_id and not self.env.context.get(SERVER_KEY):
            self = self.with_context(**{SERVER_KEY: server_id})  # noqa: PLW0642
        return super().message_process(
            model, message, custom_values=custom_values, **kwargs
        )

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
