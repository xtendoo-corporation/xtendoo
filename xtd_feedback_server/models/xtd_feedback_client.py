import hashlib
import hmac
import ipaddress
import secrets
import time
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.xtd_ai.tools import feedback_protocol as protocol

from .xtd_feedback_submission import FeedbackRefused

GRACE_DAYS = 7
PREFIX_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
SEEN_EVERY = timedelta(minutes=10)


def _hash(token):
    # A plain digest is enough: the secret has 256 random bits
    return hashlib.sha256(token.encode()).hexdigest()


class XtdFeedbackClient(models.Model):
    _name = "xtd.feedback.client"
    _description = "Customer allowed to send suggestions"
    _order = "name"

    name = fields.Char(string="Cliente", required=True)
    partner_id = fields.Many2one("res.partner", string="Contacto")
    active = fields.Boolean(default=True)
    token_prefix = fields.Char(
        string="Prefijo del token", readonly=True, copy=False, index=True
    )
    token_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    previous_prefix = fields.Char(readonly=True, copy=False, index=True)
    previous_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    previous_valid_until = fields.Datetime(
        string="Token anterior válido hasta", readonly=True, copy=False
    )
    daily_limit = fields.Integer(
        string="Máximo por día", default=protocol.DAILY_LIMIT, required=True
    )
    max_storage_mb = fields.Integer(
        string="Máximo guardado (MB)",
        default=500,
        required=True,
        help="Espacio que pueden ocupar sus envíos hasta que se borran.",
    )
    allowed_ips = fields.Char(
        string="IP permitidas",
        help="Direcciones o redes separadas por comas. Vacío: cualquiera.",
    )
    last_seen = fields.Datetime(string="Última conexión", readonly=True, copy=False)
    last_version = fields.Char(string="Versión de xtd_ai", readonly=True, copy=False)
    submission_ids = fields.One2many("xtd.feedback.submission", "client_id")

    _token_prefix_unique = models.Constraint(
        "UNIQUE(token_prefix)", "El prefijo del token debe ser único."
    )
    _daily_limit_positive = models.Constraint(
        "CHECK(daily_limit > 0)", "El máximo por día debe ser mayor que cero."
    )

    _max_storage_positive = models.Constraint(
        "CHECK(max_storage_mb > 0)", "El máximo guardado debe ser mayor que cero."
    )

    @api.constrains("allowed_ips")
    def _check_allowed_ips(self):
        for client in self:
            try:
                client._xtd_feedback_networks()
            except ValueError:
                raise ValidationError(
                    self.env._("Las IP permitidas no son válidas.")
                ) from None

    def _xtd_feedback_networks(self):
        self.ensure_one()
        return [
            ipaddress.ip_network(item.strip(), strict=False)
            for item in (self.allowed_ips or "").split(",")
            if item.strip()
        ]

    # ------------------------------------------------------------------
    # Tokens
    # ------------------------------------------------------------------
    def _xtd_feedback_new_token(self):
        """Mint a token and return it: this is the only time it exists in clear."""
        self.ensure_one()
        prefix = "".join(secrets.choice(PREFIX_ALPHABET) for _i in range(8))
        token = f"xtdfb_{prefix}_{secrets.token_urlsafe(32)}"
        # sudo: the hashes are not readable by the managers of the clients
        client = self.sudo()
        client.write(
            {
                "previous_prefix": client.token_prefix,
                "previous_hash": client.token_hash,
                "previous_valid_until": fields.Datetime.now()
                + timedelta(days=GRACE_DAYS)
                if client.token_hash
                else False,
                "token_prefix": prefix,
                "token_hash": _hash(token),
            }
        )
        return token

    def _xtd_feedback_check_manager(self):
        if not self.env.user.has_group(
            "xtd_feedback_server.group_xtd_feedback_manager"
        ):
            raise AccessError(self.env._("No puedes gestionar los tokens."))

    def action_new_token(self):
        self.ensure_one()
        self._xtd_feedback_check_manager()
        self.check_access("write")
        token = self._xtd_feedback_new_token()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Token nuevo: cópialo ahora, no se vuelve a ver"),
                "message": token,
                "type": "warning",
                "sticky": True,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_revoke_tokens(self):
        """Refuse every token of the client at once, the previous one included."""
        self.ensure_one()
        self._xtd_feedback_check_manager()
        self.check_access("write")
        # sudo: see ``_xtd_feedback_new_token``
        self.sudo().write(
            {
                "token_prefix": False,
                "token_hash": False,
                "previous_prefix": False,
                "previous_hash": False,
                "previous_valid_until": False,
            }
        )

    # ------------------------------------------------------------------
    # Requests (called as superuser by the controller)
    # ------------------------------------------------------------------
    @api.model
    def _xtd_feedback_authenticate(self, header, remote_addr):
        """``(client, token)`` or ``FeedbackRefused(401)``, always the same one."""
        refused = FeedbackRefused(401, "unauthorized")
        scheme, _sep, token = (header or "").partition(" ")
        match = protocol.TOKEN_RE.fullmatch(token.strip())
        if scheme.lower() != "bearer" or not match:
            raise refused
        token, prefix = match.group(0), match.group(1)
        client = self.search(
            ["|", ("token_prefix", "=", prefix), ("previous_prefix", "=", prefix)],
            limit=1,
        )
        if client.token_prefix == prefix:
            expected = client.token_hash
        elif (
            client.previous_valid_until
            and client.previous_valid_until > fields.Datetime.now()
        ):
            expected = client.previous_hash
        else:
            expected = None
        if not hmac.compare_digest(expected or "", _hash(token)):
            raise refused
        networks = client._xtd_feedback_networks()
        if networks:
            try:
                address = ipaddress.ip_address(remote_addr or "")
            except ValueError:
                raise refused from None
            if not any(address in network for network in networks):
                raise refused
        return client, token

    def _xtd_feedback_check_signature(
        self, token, timestamp, signature, method, path, body
    ):
        self.ensure_one()
        refused = FeedbackRefused(401, "unauthorized")
        if not (timestamp or "").isascii() or not (timestamp or "").isdigit():
            raise refused
        if len(timestamp) > 12 or (
            abs(time.time() - int(timestamp)) > protocol.CLOCK_SKEW
        ):
            raise refused
        expected = protocol.sign(token, timestamp, method, path, body)
        if not hmac.compare_digest(expected.encode(), (signature or "").encode()):
            raise refused
        now = fields.Datetime.now()
        if not self.last_seen or self.last_seen < now - SEEN_EVERY:
            self.last_seen = now
