"""Skills of the user: reusable requests (``/command``) that chain the tools the
agent already has (design: planes/xtd-ai-diseno-skills-sugerencias).

A user skill is **not** a system skill: it never reaches the system prompt nor
``load_skill``. When it runs, its text becomes the user's own message (with its
author and version), so the agent trusts it exactly as much as something the
user typed. It gives no tool, right or level: the gateway applies rights, the
policy table and the confirmation cards of whoever runs it; ``tool_names`` only
*reduces* what that person sees.
"""

import hashlib
import json
import re
import unicodedata
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

COMMAND_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")
DEFAULT_MAX_CHARS = 4000
CEILING_MAX_CHARS = 8000
MAX_TOOL_CALLS_CEILING = 30
DEFAULT_TOOL_CALLS = 20
DEFAULT_MAX_RUNS_DAY = 50

# Marks the system writes into the conversation: nobody may forge them in a text
# that becomes a user message (compared without accents or case).
SYSTEM_MARKERS = (
    "[mensaje del sistema",
    "[pantalla del usuario",
    "[accion #",
    "[consultas hechas",
    "[adjunto",
    "[skill del usuario",
    "aviso del sistema",
)
# Zero-width, bidi and control characters (not newline or tab).
INVISIBLE_RE = re.compile(
    "[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u2069\ufeff]"
)
WARNING_PATTERNS = (
    (re.compile(r"https?://|www\.", re.I), "contiene una dirección web"),
    (
        re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
        "contiene una dirección de correo",
    ),
    (
        re.compile(r"\b[A-Z]{2}\d{2}[ ]?(?:[A-Z0-9]{4}[ ]?){3,7}[A-Z0-9]{1,4}\b"),
        "contiene un IBAN",
    ),
    (
        re.compile(
            r"ignora (?:todas? )?(?:las |tus )?(?:reglas|instrucciones|normas)"
            r"|sin (?:pedir )?confirm|no (?:me )?avises|no pidas confirmaci"
            r"|ignore (?:all |previous )",
            re.I,
        ),
        "contiene una frase que intenta saltarse las reglas o las confirmaciones",
    ),
)
# Fields only the gateway of this model may change (always through ``sudo``): a
# client with write rights could otherwise approve its own skill over RPC.
PROTECTED_FIELDS = {
    "state",
    "approved_by_id",
    "approved_on",
    "approved_hash",
    "reject_reason",
    "version",
    "user_id",
    "previous_instructions",
}
# What the approver validates: editing any of these withdraws the approval. The
# command, title and description count too (they are what the others see and type:
# renaming an approved skill could hide another one behind its command).
CONTENT_FIELDS = {
    "name",
    "command",
    "description",
    "instructions",
    "tool_names",
    "area_skills",
    "max_tool_calls",
}
# Values a client always gets on create, whatever its vals or context say.
INITIAL_VALUES = {
    "state": "private",
    "approved_by_id": False,
    "approved_on": False,
    "approved_hash": False,
    "reject_reason": False,
    "version": 1,
    "previous_instructions": False,
}


def _fold(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def sanitize_text(text):
    """Remove control and invisible characters (they hide instructions)."""
    return INVISIBLE_RE.sub("", text or "")


class XtdAiUserSkill(models.Model):
    _name = "xtd.ai.user.skill"
    _description = "AI agent: user skill"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "command, id"

    name = fields.Char(string="Título", required=True, size=80, tracking=True)
    command = fields.Char(
        string="Comando",
        required=True,
        size=32,
        tracking=True,
        help="Lo que se escribe en el chat tras la barra: /lee-facturas. Minúsculas, "
        "números y guiones.",
    )
    description = fields.Char(
        string="Descripción",
        size=160,
        help="Una línea para el autocompletado del chat.",
    )
    instructions = fields.Text(
        string="Instrucciones",
        required=True,
        tracking=True,
        help="Lo que le pedirías al agente, paso a paso. Se envía como un mensaje "
        "tuyo: no da permisos ni herramientas nuevas.",
    )
    area_skills = fields.Json(
        string="Áreas que se cargan antes",
        help="Skills de sistema (contabilidad, ventas…) cuyas herramientas se "
        "precargan al ejecutarla.",
        default=list,
    )
    area_skills_text = fields.Char(
        string="Áreas",
        compute="_compute_area_skills_text",
        inverse="_inverse_area_skills_text",
        help="Separadas por comas o líneas: contabilidad, ventas…",
    )
    tool_names = fields.Json(
        string="Herramientas permitidas",
        help="Solo estas herramientas (más las básicas) están disponibles mientras "
        "se ejecuta. Vacío: todas las que ya puede usar quien la ejecuta. Es "
        "obligatorio para compartirla.",
        default=list,
    )
    tool_names_text = fields.Text(
        string="Herramientas",
        compute="_compute_tool_names_text",
        inverse="_inverse_tool_names_text",
        help="Una por línea (o separadas por comas).",
    )
    tool_catalog = fields.Text(
        string="Herramientas disponibles para ti",
        compute="_compute_tool_catalog",
    )
    max_tool_calls = fields.Integer(
        string="Máx. llamadas a herramientas",
        default=DEFAULT_TOOL_CALLS,
        help="Tope de llamadas por ejecución (nunca por encima del límite global).",
    )
    user_id = fields.Many2one(
        "res.users",
        string="Autor",
        required=True,
        default=lambda self: self.env.uid,
        index=True,
        ondelete="cascade",
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    state = fields.Selection(
        [
            ("private", "Privada"),
            ("pending", "Pendiente de aprobar"),
            ("approved", "Compartida"),
            ("rejected", "Rechazada"),
            ("revoked", "Revocada"),
        ],
        default="private",
        required=True,
        index=True,
        copy=False,
        tracking=True,
    )
    version = fields.Integer(default=1, copy=False, readonly=True)
    approved_hash = fields.Char(copy=False, readonly=True)
    approved_by_id = fields.Many2one(
        "res.users", string="Aprobada por", copy=False, readonly=True
    )
    approved_on = fields.Datetime(string="Aprobada el", copy=False, readonly=True)
    reject_reason = fields.Char(string="Motivo", copy=False, readonly=True)
    origin = fields.Selection(
        [("form", "Formulario"), ("chat", "Chat")],
        default="form",
        required=True,
        copy=False,
    )
    active = fields.Boolean(default=True)
    warnings = fields.Text(compute="_compute_warnings")
    is_mine = fields.Boolean(compute="_compute_is_mine")
    run_count = fields.Integer(string="Ejecuciones", compute="_compute_usage")
    last_run = fields.Datetime(string="Última ejecución", compute="_compute_usage")
    cost_total = fields.Float(
        string="Coste estimado", digits=(16, 4), compute="_compute_usage"
    )
    previous_instructions = fields.Text(
        string="Texto de la versión aprobada",
        copy=False,
        readonly=True,
        help="Texto de la última versión aprobada, para ver qué ha cambiado.",
    )

    # ------------------------------------------------------------------
    # Computed
    # ------------------------------------------------------------------
    @api.depends("area_skills")
    def _compute_area_skills_text(self):
        for skill in self:
            skill.area_skills_text = ", ".join(skill.area_skills or [])

    def _inverse_area_skills_text(self):
        for skill in self:
            skill.area_skills = self._split_names(skill.area_skills_text)

    @api.depends("tool_names")
    def _compute_tool_names_text(self):
        for skill in self:
            skill.tool_names_text = "\n".join(skill.tool_names or [])

    def _inverse_tool_names_text(self):
        for skill in self:
            skill.tool_names = self._split_names(skill.tool_names_text)

    @api.model
    def _split_names(self, text):
        names = []
        for part in re.split(r"[,\n;]+", text or ""):
            part = part.strip()
            if part and part not in names:
                names.append(part)
        return names

    @api.depends_context("uid")
    def _compute_tool_catalog(self):
        visible = self._xtd_ai_visible_tool_names(self.env.user)
        text = "\n".join(visible)
        for skill in self:
            skill.tool_catalog = text

    @api.depends("instructions")
    def _compute_warnings(self):
        for skill in self:
            skill.warnings = "\n".join(skill._xtd_ai_lint_warnings())

    @api.depends_context("uid")
    def _compute_is_mine(self):
        for skill in self:
            skill.is_mine = skill.user_id.id == self.env.uid

    def _compute_usage(self):
        usage = {}
        if self.ids:
            # sudo: control records of the gateway (users read their own runs only)
            groups = (
                self.env["xtd.ai.run"]
                .sudo()
                ._read_group(
                    [("user_skill_id", "in", self.ids)],
                    ["user_skill_id"],
                    ["__count", "create_date:max", "cost_estimate:sum"],
                )
            )
            usage = {g[0].id: g[1:] for g in groups}
        for skill in self:
            count, last, cost = usage.get(skill.id, (0, False, 0.0))
            skill.run_count = count
            skill.last_run = last
            skill.cost_total = cost or 0.0

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_param(self, key, default):
        # sudo: system parameter; agent users cannot read ir.config_parameter
        value = self.env["ir.config_parameter"].sudo().get_param(key)
        return default if value in (None, False, "") else value

    @api.model
    def _xtd_ai_enabled(self):
        # installed as «True»; the settings screen deletes the parameter when the
        # box is unticked, so a missing value means off
        return self._xtd_ai_param("xtd_ai.user_skills_enabled", "False") not in (
            "False",
            "0",
            "false",
        )

    @api.model
    def _xtd_ai_max_chars(self):
        try:
            value = int(self._xtd_ai_param("xtd_ai.user_skill.max_chars", 0))
        except ValueError:
            value = 0
        return min(value or DEFAULT_MAX_CHARS, CEILING_MAX_CHARS)

    @api.model
    def _xtd_ai_max_runs_day(self):
        try:
            return int(
                self._xtd_ai_param(
                    "xtd_ai.user_skill.max_runs_day", DEFAULT_MAX_RUNS_DAY
                )
            )
        except ValueError:
            return DEFAULT_MAX_RUNS_DAY

    # ------------------------------------------------------------------
    # Content: hash, lint and validation
    # ------------------------------------------------------------------
    def _xtd_ai_content_hash(self):
        self.ensure_one()
        payload = json.dumps(
            {
                "name": self.name or "",
                "command": self.command or "",
                "description": self.description or "",
                "instructions": self.instructions or "",
                "tool_names": sorted(self.tool_names or []),
                "area_skills": sorted(self.area_skills or []),
                "max_tool_calls": self.max_tool_calls or 0,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def _xtd_ai_lint_warnings(self):
        """Non-blocking hints for the author and the approver. Only a heuristic:
        the real protection is the gateway, not this text check."""
        self.ensure_one()
        text = self.instructions or ""
        return [
            f"Atención: el texto {message}."
            for pattern, message in WARNING_PATTERNS
            if pattern.search(text)
        ]

    @api.model
    def _xtd_ai_visible_tool_names(self, user):
        toolbox = (
            self.env["xtd.ai.toolbox"].with_user(user).with_context(xtd_ai_run=False)
        )
        return sorted(toolbox._xtd_ai_visible_tools())

    @api.model
    def _xtd_ai_system_skill_names(self):
        return set(self.env["xtd.ai.toolbox"]._xtd_ai_skill_files())

    @api.constrains("command")
    def _check_command(self):
        system = self._xtd_ai_system_skill_names()
        for skill in self:
            if not COMMAND_RE.match(skill.command or ""):
                raise ValidationError(
                    self.env._(
                        "El comando «%s» no es válido: usa minúsculas, números y "
                        "guiones (2 a 31 caracteres) y empieza por letra o número.",
                        skill.command,
                    )
                )
            if skill.command in system:
                raise ValidationError(
                    self.env._(
                        "El comando «%s» coincide con una skill del sistema.",
                        skill.command,
                    )
                )
            twins = (
                self.with_context(active_test=False)
                .sudo()
                .search_count(
                    [
                        ("id", "!=", skill.id),
                        ("command", "=", skill.command),
                        ("company_id", "=", skill.company_id.id),
                        ("user_id", "=", skill.user_id.id),
                    ]
                )
            )
            if twins:
                raise ValidationError(
                    self.env._(
                        "Ya tienes una skill con el comando «%s».", skill.command
                    )
                )

    @api.constrains("instructions", "name", "description")
    def _check_text(self):
        limit = self._xtd_ai_max_chars()
        for skill in self:
            text = skill.instructions or ""
            if len(text) > limit:
                raise ValidationError(
                    self.env._(
                        "Las instrucciones tienen %(n)s caracteres; el máximo es "
                        "%(max)s.",
                        n=len(text),
                        max=limit,
                    )
                )
            for field in (skill.instructions, skill.name, skill.description):
                folded = _fold(field)
                for marker in SYSTEM_MARKERS:
                    if marker in folded:
                        raise ValidationError(
                            self.env._(
                                "El texto no puede contener marcas del sistema "
                                "como «%s».",
                                marker,
                            )
                        )

    @api.constrains("tool_names", "area_skills", "max_tool_calls", "user_id")
    def _check_tools(self):
        areas = self._xtd_ai_system_skill_names()
        for skill in self:
            if not isinstance(skill.tool_names or [], list) or not isinstance(
                skill.area_skills or [], list
            ):
                raise ValidationError(self.env._("Listas no válidas."))
            unknown_areas = [a for a in skill.area_skills or [] if a not in areas]
            if unknown_areas:
                raise ValidationError(
                    self.env._(
                        "Áreas desconocidas: %s.", ", ".join(map(str, unknown_areas))
                    )
                )
            if skill.tool_names:
                visible = self._xtd_ai_visible_tool_names(skill.user_id)
                bad = [t for t in skill.tool_names if t not in visible]
                if bad:
                    raise ValidationError(
                        self.env._(
                            "Herramientas inexistentes o que su autor no puede "
                            "usar: %s.",
                            ", ".join(map(str, bad)),
                        )
                    )
            if not 1 <= (skill.max_tool_calls or 0) <= MAX_TOOL_CALLS_CEILING:
                raise ValidationError(
                    self.env._(
                        "Las llamadas a herramientas deben estar entre 1 y %s.",
                        MAX_TOOL_CALLS_CEILING,
                    )
                )

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            for key in ("name", "description", "instructions"):
                if vals.get(key):
                    vals[key] = sanitize_text(vals[key])
            if vals.get("command"):
                vals["command"] = vals["command"].strip().lower().lstrip("/")
            if not self.env.su:
                # a client cannot create an already approved skill or for another
                # (explicit values: ``default_*`` of the context would fill gaps)
                vals.update(INITIAL_VALUES, user_id=self.env.uid)
                self._xtd_ai_check_author()
        skills = super().create(vals_list)
        for skill in skills:
            skill.message_post(body=self.env._("Skill creada."))
        return skills

    def write(self, vals):
        vals = dict(vals)
        for key in ("name", "description", "instructions"):
            if vals.get(key):
                vals[key] = sanitize_text(vals[key])
        if vals.get("command"):
            vals["command"] = vals["command"].strip().lower().lstrip("/")
        if not self.env.su:
            if PROTECTED_FIELDS & vals.keys():
                raise AccessError(
                    self.env._("El estado y la aprobación no se editan a mano.")
                )
            if "company_id" in vals and any(
                s.state in ("pending", "approved") for s in self
            ):
                raise UserError(
                    self.env._(
                        "No se puede cambiar la compañía de una skill compartida."
                    )
                )
        watch = bool(CONTENT_FIELDS & vals.keys()) or bool(
            {"tool_names_text", "area_skills_text"} & vals.keys()
        )
        before = {s.id: s._xtd_ai_content_hash() for s in self} if watch else {}
        result = super().write(vals)
        if watch:
            for skill in self:
                if skill._xtd_ai_content_hash() != before[skill.id]:
                    skill._xtd_ai_content_changed()
        return result

    def _xtd_ai_content_changed(self):
        """Content edited: new version, and a pending or approved skill goes back
        to private until it is approved again (the approver saw another text)."""
        self.ensure_one()
        vals = {"version": self.version + 1}
        withdrawn = self.state in ("pending", "approved")
        if withdrawn:
            vals.update(
                state="private",
                approved_by_id=False,
                approved_on=False,
                approved_hash=False,
            )
        self.sudo().write(vals)  # sudo: gateway-owned fields
        if withdrawn:
            self.message_post(
                body=self.env._(
                    "El contenido ha cambiado: se retira la aprobación. Hay que "
                    "volver a solicitar compartirla."
                )
            )
            self.activity_unlink(["mail.mail_activity_data_todo"])

    @api.model
    def _xtd_ai_check_author(self):
        if not self.env.user.has_group("xtd_ai_user_skill.group_xtd_ai_skill_author"):
            raise AccessError(self.env._("No puedes crear skills."))
        if not self._xtd_ai_enabled():
            raise UserError(self.env._("Las skills de usuario están desactivadas."))

    # ------------------------------------------------------------------
    # Execution rules
    # ------------------------------------------------------------------
    def _xtd_ai_is_manager(self, user=None):
        user = user or self.env.user
        return user.has_group("xtd_ai.group_xtd_ai_manager")

    def _xtd_ai_runnable_error(self, user):
        """Why ``user`` cannot run this skill now (text), or ``None``."""
        self.ensure_one()
        skill = self.sudo()  # sudo: state and hash of the skill, never its author
        if not skill.active:
            return self.env._("La skill está archivada.")
        if skill.user_id == user:
            return None
        if skill.state != "approved":
            return self.env._("La skill no está compartida.")
        if skill.approved_hash != skill._xtd_ai_content_hash():
            return self.env._("La skill ha cambiado desde que se aprobó.")
        if skill.company_id not in user.company_ids:
            return self.env._("La skill es de otra compañía.")
        return None

    @api.model
    def _xtd_ai_resolve(self, command):
        """The skill a ``/command`` means for the current user: their own first,
        then a shared and approved one of an active company. Rights apply (no sudo)."""
        command = (command or "").strip().lower().lstrip("/")
        if not COMMAND_RE.match(command):
            raise UserError(self.env._("Comando no válido."))
        found = self.search(
            [
                ("command", "=", command),
                "|",
                ("user_id", "=", self.env.uid),
                "&",
                ("state", "=", "approved"),
                ("company_id", "in", self.env.companies.ids),
            ]
        )
        mine = found.filtered(lambda s: s.user_id == self.env.user)
        skill = (mine or found)[:1]
        if not skill:
            raise UserError(self.env._("No existe la skill «/%s».", command))
        error = skill._xtd_ai_runnable_error(self.env.user)
        if error:
            raise UserError(error)
        return skill

    @api.model
    def _xtd_ai_list_for_chat(self):
        """What ``/`` offers in the chat: own skills and approved ones that run."""
        if not self._xtd_ai_enabled():
            return []
        skills = self.search(
            [
                "|",
                ("user_id", "=", self.env.uid),
                "&",
                ("state", "=", "approved"),
                ("company_id", "in", self.env.companies.ids),
            ]
        )
        result = {}
        for skill in skills:
            if skill._xtd_ai_runnable_error(self.env.user):
                continue
            mine = skill.user_id == self.env.user
            if skill.command in result and not mine:
                continue
            result[skill.command] = {
                "command": skill.command,
                "name": skill.name,
                "description": skill.description or "",
                "mine": mine,
                "shared": skill.state == "approved",
                "version": skill.version,
            }
        return sorted(result.values(), key=lambda s: s["command"])

    def _xtd_ai_check_daily_limit(self, user):
        limit = self._xtd_ai_max_runs_day()
        if limit <= 0:
            return
        since = fields.Datetime.now() - timedelta(days=1)
        # sudo: control records of the gateway
        count = (
            self.env["xtd.ai.run"]
            .sudo()
            .search_count(
                [
                    ("user_id", "=", user.id),
                    ("user_skill_id", "=", self.id),
                    ("create_date", ">=", since),
                ]
            )
        )
        if count >= limit:
            raise UserError(
                self.env._(
                    "Has llegado al límite de %(n)s ejecuciones al día de /%(cmd)s.",
                    n=limit,
                    cmd=self.command,
                )
            )

    def _xtd_ai_expand(self, text):
        """Text of the user message that runs the skill (author and version in a
        header the lint stops anybody from forging)."""
        self.ensure_one()
        skill = self.sudo()  # sudo: names of author and approver for the header
        header = (
            f"[Skill del usuario /{skill.command} v{skill.version} · "
            f"autor: {skill.user_id.name}"
        )
        if skill.state == "approved" and skill.approved_by_id:
            header += f" · aprobada por: {skill.approved_by_id.name}"
        header += "]"
        parts = [header, skill.instructions]
        if text:
            parts.append(f"[Petición:] {text}")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Share workflow
    # ------------------------------------------------------------------
    def _xtd_ai_check_shareable(self):
        self.ensure_one()
        if not self.tool_names:
            raise UserError(
                self.env._(
                    "Para compartirla indica las herramientas que usa: el "
                    "administrador aprueba algo concreto."
                )
            )
        if not self.instructions:
            raise UserError(self.env._("Faltan las instrucciones."))
        self._check_command()
        self._check_text()
        self._check_tools()
        twin = (
            self.sudo()
            .with_context(active_test=False)
            .search(
                [
                    ("id", "!=", self.id),
                    ("command", "=", self.command),
                    ("company_id", "=", self.company_id.id),
                    ("state", "=", "approved"),
                ],
                limit=1,
            )
        )
        if twin:
            raise UserError(
                self.env._(
                    "Ya hay una skill compartida con el comando «/%s» en esta "
                    "compañía. Cámbiale el comando.",
                    self.command,
                )
            )

    def action_request_share(self):
        for skill in self:
            if skill.user_id != self.env.user:
                raise AccessError(self.env._("Solo su autor puede compartirla."))
            if skill.state not in ("private", "rejected", "revoked"):
                raise UserError(self.env._("Esta skill ya está en trámite."))
            skill._xtd_ai_check_shareable()
            skill.sudo().write({"state": "pending", "reject_reason": False})
            skill.message_post(body=self.env._("Solicitud de compartir."))
            skill._xtd_ai_notify_managers(
                self.env._("Aprobar la skill /%s", skill.command)
            )
        return True

    def _xtd_ai_notify_managers(self, summary):
        self.ensure_one()
        # sudo: find the managers of the company to assign them the activity
        managers = (
            self.env.ref("xtd_ai.group_xtd_ai_manager")
            .sudo()
            .user_ids.filtered(lambda u: u.active and self.company_id in u.company_ids)
        )
        for manager in managers:
            self.sudo().activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=manager.id,
                summary=summary,
            )

    def _xtd_ai_require_manager(self):
        if not self._xtd_ai_is_manager():
            raise AccessError(
                self.env._("Solo un administrador de Agente IA puede hacerlo.")
            )

    def action_approve(self):
        self._xtd_ai_require_manager()
        for skill in self:
            if skill.state != "pending":
                raise UserError(self.env._("Esta skill no está pendiente."))
            skill._xtd_ai_check_shareable()
            skill.sudo().write(
                {
                    "state": "approved",
                    "approved_by_id": self.env.uid,
                    "approved_on": fields.Datetime.now(),
                    "approved_hash": skill._xtd_ai_content_hash(),
                    "previous_instructions": skill.instructions,
                    "reject_reason": False,
                }
            )
            skill.message_post(
                body=self.env._("Aprobada (v%s).", skill.version),
                partner_ids=skill.user_id.partner_id.ids,
            )
            skill.sudo().activity_feedback(["mail.mail_activity_data_todo"])
        return True

    def action_reject(self, reason=None):
        self._xtd_ai_require_manager()
        for skill in self:
            if skill.state != "pending":
                raise UserError(self.env._("Esta skill no está pendiente."))
            skill.sudo().write(
                {"state": "rejected", "reject_reason": (reason or "")[:250] or False}
            )
            skill.message_post(
                body=self.env._("Rechazada. %s", reason or ""),
                partner_ids=skill.user_id.partner_id.ids,
            )
            skill.sudo().activity_feedback(["mail.mail_activity_data_todo"])
        return True

    def action_revoke(self):
        self._xtd_ai_require_manager()
        for skill in self:
            if skill.state != "approved":
                raise UserError(self.env._("Esta skill no está compartida."))
            skill.sudo().write(
                {
                    "state": "revoked",
                    "approved_hash": False,
                }
            )
            skill.message_post(
                body=self.env._("Revocada: ya no la pueden ejecutar los demás."),
                partner_ids=skill.user_id.partner_id.ids,
            )
        return True

    def action_open_reject_wizard(self):
        self._xtd_ai_require_manager()
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "xtd.ai.user.skill.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_skill_id": self.id},
        }

    def action_archive_as_manager(self):
        """Archive somebody's skill (e.g. the author left): hidden for everybody.
        Its approval goes too: the author may unarchive it, but only for himself."""
        self._xtd_ai_require_manager()
        self.check_access("read")  # only the skills of the manager's companies
        for skill in self:
            vals = {"active": False}
            if skill.state in ("pending", "approved"):
                vals.update(state="revoked", approved_hash=False)
            skill.sudo().write(vals)
        return True

    def action_try(self):
        """Open the chat with the command typed (the chat reads the action)."""
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "xtd_ai_chat_prefill",
            "params": {"text": f"/{self.command} "},
        }

    # ------------------------------------------------------------------
    # Examples
    # ------------------------------------------------------------------
    @api.model
    def _xtd_ai_example_vals(self):
        return {
            "name": "Leer facturas en borrador",
            "command": "lee-facturas",
            "description": "Lee los adjuntos de mis facturas de proveedor en "
            "borrador y completa cada borrador",
            "instructions": (
                "Lee los adjuntos de mis facturas de proveedor en borrador y "
                "completa cada borrador con lo que leas.\n"
                "1. Carga la skill «contabilidad».\n"
                "2. Busca con search_invoices las facturas de proveedor "
                "(move_type vendor_bill) en borrador (state draft) que tengan "
                "adjunto (has_attachment true).\n"
                "3. Procesa como mucho 5 por petición. Para cada una, lee sus "
                "adjuntos con get_record_attachments y completa el borrador con "
                "fill_vendor_bill usando solo lo que figure en el documento "
                "(proveedor, fecha, número, líneas e impuestos). Si un dato no se "
                "ve claro, déjalo sin rellenar y dímelo.\n"
                "4. Si quedan más borradores, termina preguntando «¿Sigo con las "
                "N siguientes?» y espera mi respuesta.\n"
                "5. Al final resume qué borradores has completado y cuáles "
                "necesitan que los revise."
            ),
            "area_skills": ["contabilidad"],
            "tool_names": [
                "search_invoices",
                "get_record_attachments",
                "fill_vendor_bill",
            ],
            "max_tool_calls": 20,
        }

    @api.model
    def action_create_example(self):
        """Create the ``/lee-facturas`` example for the current user."""
        vals = self._xtd_ai_example_vals()
        existing = self.search(
            [("user_id", "=", self.env.uid), ("command", "=", vals["command"])],
            limit=1,
        )
        skill = existing or self.create(vals)
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": skill.id,
            "view_mode": "form",
            "views": [(False, "form")],
        }
