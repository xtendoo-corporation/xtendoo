from odoo import api, fields, models

from odoo.addons.xtd_ai.tools import feedback_protocol as protocol

AREAS = [
    ("sales", "Ventas"),
    ("purchase", "Compras"),
    ("accounting", "Contabilidad"),
    ("stock", "Inventario"),
    ("crm", "CRM"),
    ("project", "Proyectos"),
    ("expense", "Gastos"),
    ("calendar", "Calendario"),
    ("chat", "Chat"),
    ("other", "Otra"),
]
LIMITS = [
    ("write_list", "No está en la lista de escritura"),
    ("policy", "Lo frena la política (N3/N4)"),
    ("missing_tool", "Falta una herramienta"),
    ("attachments", "Documentos"),
    ("model", "Modelo o esfuerzo bajo"),
    ("memory", "Memoria de la conversación"),
    ("client_setup", "Configuración del cliente"),
    ("bug", "Error del módulo"),
    ("other", "Otro"),
]
EXISTS = [("yes", "Sí"), ("partial", "En parte"), ("no", "No")]
RECOMMENDATIONS = [
    ("implement", "Implementar"),
    ("reject", "No implementar"),
    ("configure", "Es configuración"),
    ("train", "Es formación"),
    ("duplicate", "Duplicada"),
]
EFFORTS = [("s", "S (horas)"), ("m", "M (1-2 días)"), ("l", "L (semana)"), ("xl", "XL")]
RISKS = [("low", "Bajo"), ("medium", "Medio"), ("high", "Alto")]
STATES = [
    ("pending", "Recibiendo"),
    ("queued", "En cola"),
    ("done", "Analizada"),
    ("budget", "Sin presupuesto este mes"),
    ("error", "Análisis no disponible"),
]


class ProjectTask(models.Model):
    _inherit = "project.task"

    xtd_fb_submission_ids = fields.One2many(
        "xtd.feedback.submission",
        "task_id",
        groups="base.group_user",  # employees, never portal
    )
    xtd_fb_client_id = fields.Many2one(
        "xtd.feedback.client", string="Cliente que sugiere", index="btree_not_null"
    )
    xtd_fb_category = fields.Selection(protocol.CATEGORIES, string="Tipo de sugerencia")
    xtd_fb_version = fields.Char(string="Versión de xtd_ai", readonly=True)
    xtd_fb_analysis_state = fields.Selection(STATES, string="Análisis", readonly=True)
    xtd_fb_analysis_error = fields.Char(string="Motivo", readonly=True)
    xtd_fb_analysis_count = fields.Integer(string="Análisis hechos", readonly=True)
    xtd_fb_analysis_cost = fields.Float(
        string="Coste (USD)", digits=(16, 4), readonly=True
    )
    xtd_fb_area = fields.Selection(AREAS, string="Área")
    xtd_fb_limit = fields.Selection(LIMITS, string="Qué lo impide")
    xtd_fb_exists = fields.Selection(EXISTS, string="¿Ya se puede hacer?")
    xtd_fb_recommendation = fields.Selection(
        RECOMMENDATIONS, string="Recomendación de la IA"
    )
    xtd_fb_effort = fields.Selection(EFFORTS, string="Esfuerzo")
    xtd_fb_risk = fields.Selection(RISKS, string="Riesgo")
    xtd_fb_confidence = fields.Integer(string="Confianza (%)")
    xtd_fb_summary = fields.Text(string="Resumen")
    xtd_fb_proposal = fields.Text(string="Propuesta")
    xtd_fb_questions = fields.Text(string="Preguntas para el cliente")
    xtd_fb_duplicate_id = fields.Many2one(
        "project.task", string="Duplicada de", index="btree_not_null"
    )

    def action_xtd_fb_reanalyze(self):
        """Ask for another analysis (counts towards the monthly budget)."""
        self.ensure_one()
        self.check_access("write")
        # sudo: the raw data stays restricted; the button only queues the job
        submission = self.sudo().xtd_fb_submission_ids[:1]
        if submission and not submission.purged:
            submission._xtd_feedback_schedule_analysis(manual=True)

    def action_xtd_fb_open_submission(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Datos del cliente"),
            "res_model": "xtd.feedback.submission",
            "res_id": self.xtd_fb_submission_ids[:1].id,
            "view_mode": "form",
        }


class XtdAiRecordRegistry(models.AbstractModel):
    _inherit = "xtd.ai.record.registry"

    @api.model
    def _xtd_ai_is_external(self, model, records):
        """A suggestion task holds what a customer wrote, even though it is
        created as superuser and has no messages from outside."""
        # sudo: only whether the task comes from a customer
        if model == "project.task" and records.sudo().xtd_fb_client_id:
            return True
        return super()._xtd_ai_is_external(model, records)
