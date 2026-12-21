from odoo import models

from odoo.addons.xtd_ai.tools import XtdAiToolError, xtd_ai_tool


class XtdAiToolboxUserSkill(models.AbstractModel):
    _name = "xtd.ai.toolbox.user.skill"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: user skills"

    _xtd_ai_skills = {"skills": "data/skills/skills.md"}
    _xtd_ai_skill_hints = {
        "skills": {
            "models": ("xtd.ai.user.skill",),
            "words": ("skill", "skills", "comando", "plantilla"),
        }
    }

    def _xtd_ai_user_skills_visible(self):
        return self.env["xtd.ai.user.skill"]._xtd_ai_enabled()

    def _xtd_ai_untrusted_run(self):
        """A run that read text from outside (attachments, web, incoming email)
        must not save a skill: a hostile document could plant instructions that
        another user would run later."""
        run_id = self.env.context.get("xtd_ai_run")
        # sudo: control record of the gateway
        run = self.env["xtd.ai.run"].sudo().browse(run_id)
        return bool(
            run.external_text
            or (
                run.conversation_id
                and run.conversation_id._xtd_ai_run_has_attachments()
            )
        )

    def _xtd_ai_user_skill_vals(self, args):
        if self._xtd_ai_untrusted_run():
            raise XtdAiToolError(
                "forbidden",
                self.env._(
                    "No se guardan skills en una petición que ha leído adjuntos o "
                    "texto de fuera de la empresa. Díselo al usuario: que la cree "
                    "él en Agente IA → Mis skills."
                ),
            )
        return {
            "command": args["command"],
            "name": args["name"].strip(),
            "description": (args.get("description") or "").strip(),
            "instructions": args["instructions"].strip(),
            "tool_names": list(args.get("tool_names") or []),
            "area_skills": list(args.get("area_skills") or []),
            "max_tool_calls": args.get("max_tool_calls") or 20,
            "origin": "chat",
        }

    @xtd_ai_tool(
        name="propose_user_skill",
        title="Guardar una skill de usuario",
        description=(
            "Guarda como skill privada del usuario (un /comando del chat) una "
            "petición que repite. Solo si el usuario lo pide de forma explícita. "
            "Siempre pide confirmación con una tarjeta que muestra el texto "
            "completo. No da permisos ni herramientas nuevas."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "pattern": "^[a-z0-9][a-z0-9-]{1,30}$",
                    "description": "Minúsculas, números y guiones: lee-facturas.",
                },
                "name": {"type": "string", "minLength": 3, "maxLength": 80},
                "description": {"type": "string", "maxLength": 160},
                "instructions": {
                    "type": "string",
                    "minLength": 10,
                    "maxLength": 8000,
                    "description": "La petición, paso a paso, en segunda persona.",
                },
                "tool_names": {
                    "type": "array",
                    "items": {"type": "string", "maxLength": 80},
                    "maxItems": 40,
                    "description": "Nombres exactos de las herramientas que usa.",
                },
                "area_skills": {
                    "type": "array",
                    "items": {"type": "string", "maxLength": 40},
                    "maxItems": 10,
                },
                "max_tool_calls": {"type": "integer", "minimum": 1, "maximum": 30},
            },
            "required": ["command", "name", "instructions"],
            "additionalProperties": False,
        },
        kind="create",
        skill="skills",
        groups=["xtd_ai_user_skill.group_xtd_ai_skill_author"],
        visible="_xtd_ai_user_skills_visible",
        preview="_xtd_ai_preview_propose_user_skill",
    )
    def tool_propose_user_skill(self, args):
        skill = self.env["xtd.ai.user.skill"].create(self._xtd_ai_user_skill_vals(args))
        return {
            "data": {"id": skill.id, "command": skill.command, "state": skill.state},
            "records": [],
        }

    def _xtd_ai_preview_propose_user_skill(self, args):
        vals = self._xtd_ai_user_skill_vals(args)
        # created and rolled back: the constraints give the same errors as saving
        skill = self.env["xtd.ai.user.skill"].create(vals)
        lines = [
            {"field": self.env._("Comando"), "value": f"/{skill.command}"},
            {"field": self.env._("Título"), "value": skill.name},
            {
                "field": self.env._("Herramientas"),
                "value": ", ".join(skill.tool_names or []) or self.env._("todas"),
            },
        ]
        if skill.area_skills:
            lines.append(
                {"field": self.env._("Áreas"), "value": ", ".join(skill.area_skills)}
            )
        # the card shows 300 characters per line: the whole text goes in pieces so
        # the user confirms exactly what will be saved
        text = skill.instructions
        pieces = [text[i : i + 280] for i in range(0, len(text), 280)]
        for index, piece in enumerate(pieces, 1):
            label = self.env._("Texto")
            if len(pieces) > 1:
                label = f"{label} {index}/{len(pieces)}"
            lines.append({"field": label, "value": piece})
        lines += [
            {"field": self.env._("Aviso"), "value": w}
            for w in skill._xtd_ai_lint_warnings()
        ]
        return {
            "summary": self.env._("Guardar la skill privada /%s", skill.command),
            "lines": lines,
        }
