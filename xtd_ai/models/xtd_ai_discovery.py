"""Generic, read-only discovery of models and fields (custom ones included).

Rules instead of lists: a model or field is visible to the agent when the user
may read it and it does not fall in the exclusions below. Nothing here is
editable from the UI and nothing is written: it only widens what the agent can
*see* and count, always with the user's own environment (ACLs, field groups,
record rules and allowed companies apply).
"""

import re

from odoo import api, models, tools

from ..tools.decorator import xtd_ai_tool
from ..tools.errors import XtdAiToolError
from .xtd_ai_record_registry import is_red_line_model

# Models the agent never discovers, whatever the user's rights.
EXCLUDED_PREFIXES = (
    "ir.",
    "base.",
    "mail.",
    "bus.",
    "queue.",
    "xtd.ai.",
    "payment.",
    "iap.",
    "res.config",
    "res.groups",
    "res.users",
)
# Field types that are never shown or filtered.
BLOCKED_TYPES = ("binary", "html", "properties", "properties_definition", "json")
BLOCKED_NAME = re.compile(
    r"password|passwd|token|secret|iban|api_?key|signature|credential|private_key"
    r"|acc_number|groups_id|group_ids|user_ids",
    re.IGNORECASE,
)
# Standard authors: anything else counts as custom code.
STANDARD_AUTHOR = re.compile(
    r"(?<!\w)(odoo s\.a\.|odoo community association|oca)(?!\w)", re.IGNORECASE
)
GROUP_TYPES = ("selection", "many2one", "boolean", "char", "integer")
MEASURE_TYPES = ("integer", "float", "monetary")
# audit dates say nothing about the business: never the default date
AUDIT_DATES = ("create_date", "write_date")
MAX_FIND = 20
MAX_FIELDS = 120
MAX_SELECTION = 25
MAX_RETURN_FIELDS = 12
DEFAULT_RETURN_FIELDS = 8
SEARCH_OPERATORS = ["=", "!=", ">", ">=", "<", "<=", "ilike"]


class XtdAiDiscovery(models.AbstractModel):
    _name = "xtd.ai.discovery"
    _description = "AI discovery rules (generic read access)"

    # ------------------------------------------------------------------
    # Rules
    # ------------------------------------------------------------------
    @api.model
    @tools.ormcache()
    def _xtd_ai_custom_modules(self):
        """Names of the installed modules whose author is not Odoo or the OCA."""
        # sudo: ir.module.module is technical; only names are used
        modules = (
            self.env["ir.module.module"].sudo().search([("state", "=", "installed")])
        )
        return frozenset(
            m.name for m in modules if not STANDARD_AUTHOR.search(m.author or "")
        )

    @api.model
    def _xtd_ai_model_allowed(self, name):
        """Whether the agent may see ``name`` for the current user."""
        if not isinstance(name, str) or name not in self.env:
            return False
        model = self.env[name]
        if model._transient or model._abstract:
            return False
        if is_red_line_model(name) or name.startswith(EXCLUDED_PREFIXES):
            return False
        return model.has_access("read")

    @api.model
    def _xtd_ai_field_allowed(self, model, field):
        """Whether the user may see ``field`` of the ``model`` recordset."""
        if field.type in BLOCKED_TYPES or BLOCKED_NAME.search(field.name):
            return False
        if field.name in ("id", "__last_update"):
            return False
        if field.type in ("one2many", "many2many") and (
            field.comodel_name
            and (
                is_red_line_model(field.comodel_name)
                or field.comodel_name.startswith(EXCLUDED_PREFIXES)
            )
        ):
            return False
        return model._has_field_access(field, "read")

    @api.model
    def _xtd_ai_is_custom_field(self, field):
        """A field created by hand or first defined by custom code. A custom
        module that only redefines a standard field (a label, a default) does
        not make it custom: ``_modules[0]`` is the module that created it."""
        if field.manual:
            return True
        return bool(field._modules) and field._modules[0] in (
            self._xtd_ai_custom_modules()
        )

    @api.model
    def _xtd_ai_is_custom_model(self, model):
        """A model created by hand or first defined by custom code."""
        if model._custom:
            return True
        return model._original_module in self._xtd_ai_custom_modules()

    @api.model
    def _xtd_ai_custom_field_names(self, model_name):
        """Fields of ``model_name`` defined by custom code or created by hand."""
        model = self.env[model_name]
        return {
            name
            for name, field in model._fields.items()
            if self._xtd_ai_is_custom_field(field)
        }

    @api.model
    def _xtd_ai_stored_fields(self, model, types, only=None):
        """``{name: field}`` of the allowed stored fields of the given types."""
        return {
            name: field
            for name, field in model._fields.items()
            if field.store
            and field.type in types
            and (only is None or name in only)
            and self._xtd_ai_field_allowed(model, field)
        }

    @api.model
    def _xtd_ai_count_spec(self, name, spec=None):
        """Spec of ``count_records``: the fixed one (plus the custom fields of
        the model) or, for a model outside the list, one built from the rules."""
        model = self.env[name]
        custom = self._xtd_ai_custom_field_names(name)
        if spec is not None:
            groups = self._xtd_ai_stored_fields(model, GROUP_TYPES, only=custom)
            measures = self._xtd_ai_stored_fields(model, MEASURE_TYPES, only=custom)
            spec = dict(spec)
            spec["fields"] = list(spec["fields"]) + [
                n for n in groups if n not in spec["fields"]
            ]
            spec["measures"] = list(spec["measures"]) + [
                n for n in measures if n not in spec["measures"]
            ]
            return spec
        dates = self._xtd_ai_stored_fields(model, ("date", "datetime"))
        date_name = next((n for n in dates if n not in AUDIT_DATES), None)
        return {
            "date": date_name,
            "fields": list(self._xtd_ai_stored_fields(model, GROUP_TYPES)),
            "measures": list(self._xtd_ai_stored_fields(model, MEASURE_TYPES)),
        }


class XtdAiToolboxDiscovery(models.AbstractModel):
    _name = "xtd.ai.toolbox.discovery"
    _inherit = "xtd.ai.toolbox"
    _description = "AI tools: discovery of models and fields"

    _xtd_ai_skills = {"datos": "data/skills/datos.md"}
    _xtd_ai_skill_hints = {
        "datos": {
            "models": (),
            "words": (
                "campo",
                "campos",
                "columna",
                "columnas",
                "modelo",
                "personalizado",
                "personalizada",
                "custom",
                "listado",
                "lista de",
            ),
        }
    }

    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="find_models",
        title="Buscar modelos de datos",
        description=(
            "Busca qué tipos de datos (modelos) existen en este Odoo, incluidos los "
            "de módulos personalizados: «avisos de obra», «rutas de reparto». Úsala "
            "cuando pregunten por algo que no sea un contacto, presupuesto, compra, "
            "factura, oportunidad, albarán, producto, tarea o gasto. query: palabras "
            "del nombre; only_custom: solo los de módulos propios o creados a mano. "
            "Después usa describe_model, search_records o count_records. No "
            "modifica datos."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 80},
                "only_custom": {"type": "boolean"},
            },
            "required": [],
            "additionalProperties": False,
        },
        kind="read",
        skill="datos",
        core=True,
    )
    def tool_find_models(self, args):
        discovery = self.env["xtd.ai.discovery"]
        domain = [("transient", "=", False)]
        for word in (args.get("query") or "").split()[:5]:
            domain += ["|", ("name", "ilike", word), ("model", "ilike", word)]
        # sudo: ir.model is technical; every row is filtered with the user's rights
        rows = self.env["ir.model"].sudo().search(domain, order="model")
        items = []
        for row in rows:
            if not discovery._xtd_ai_model_allowed(row.model):
                continue
            custom = discovery._xtd_ai_is_custom_model(self.env[row.model])
            if args.get("only_custom") and not custom:
                continue
            modules = [m.strip() for m in (row.modules or "").split(",") if m.strip()]
            items.append(
                {
                    "model": row.model,
                    "label": (row.name or row.model)[:80],
                    "custom": custom,
                    "modules": ", ".join(modules[:4]),
                }
            )
        items.sort(key=lambda i: (not i["custom"], i["model"]))
        return {"data": self._xtd_ai_list(items, limit=MAX_FIND)}

    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="describe_model",
        title="Describir un modelo",
        description=(
            "Lista los campos de un modelo (nombre técnico, etiqueta, tipo, "
            "relación, valores de una selección, si es obligatorio y si es de un "
            "módulo personalizado), también los campos propios añadidos a un modelo "
            "estándar. Úsala antes de buscar o contar por un campo que no conozcas. "
            "query: parte del nombre o etiqueta; custom_only: solo los campos "
            "personalizados. Solo ves los campos que el usuario puede leer. No "
            "modifica datos."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "model": {"type": "string", "maxLength": 64},
                "query": {"type": "string", "maxLength": 60},
                "custom_only": {"type": "boolean"},
            },
            "required": ["model"],
            "additionalProperties": False,
        },
        kind="read",
        skill="datos",
    )
    def tool_describe_model(self, args):
        name = args["model"]
        discovery = self.env["xtd.ai.discovery"]
        if not discovery._xtd_ai_model_allowed(name):
            raise XtdAiToolError(
                "validation",
                self.env._("Ese modelo no existe o no está disponible (%s).", name),
            )
        model = self.env[name]
        custom = discovery._xtd_ai_custom_field_names(name)
        needle = (args.get("query") or "").strip().lower()
        rows = []
        for fname, field in model._fields.items():
            if not discovery._xtd_ai_field_allowed(model, field):
                continue
            label = field._description_string(self.env) or fname
            if needle and needle not in fname.lower() and needle not in label.lower():
                continue
            if args.get("custom_only") and fname not in custom:
                continue
            row = {
                "name": fname,
                "label": label[:80],
                "type": field.type,
                "required": bool(field.required),
                "stored": bool(field.store),
                "custom": fname in custom,
            }
            if field.comodel_name:
                row["relation"] = field.comodel_name
            if field.type == "selection":
                row["selection"] = [
                    [key, str(text)[:60]]
                    for key, text in field._description_selection(self.env)
                ][:MAX_SELECTION]
            rows.append(row)
        rows.sort(key=lambda r: (not r["custom"], r["name"]))
        data = self._xtd_ai_list(rows, limit=MAX_FIELDS)
        data.update(
            model=name,
            label=(self.env["ir.model"]._get(name).name or name)[:80],
        )
        return {"data": data}

    # ------------------------------------------------------------------
    @xtd_ai_tool(
        name="search_records",
        title="Buscar registros de cualquier modelo",
        description=(
            "Lista registros de cualquier modelo que el usuario pueda leer, "
            "también de módulos personalizados, con los campos que pidas. model: "
            "nombre técnico (find_models). fields: hasta 12 campos (describe_model); "
            "sin ellos devuelve el nombre y unos pocos campos. filters: campo, "
            "operador y valor (selección: su clave; contacto o usuario: id o "
            "nombre). order_by: un campo; descending: orden inverso. Para totales "
            "usa count_records. No modifica datos."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "model": {"type": "string", "maxLength": 64},
                "fields": {
                    "type": "array",
                    "maxItems": MAX_RETURN_FIELDS,
                    "items": {"type": "string", "maxLength": 40},
                },
                "filters": {
                    "type": "array",
                    "maxItems": 5,
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {"type": "string", "maxLength": 40},
                            "operator": {"type": "string", "enum": SEARCH_OPERATORS},
                            "value": {"type": "string", "maxLength": 100},
                        },
                        "required": ["field", "operator", "value"],
                        "additionalProperties": False,
                    },
                },
                "order_by": {"type": "string", "maxLength": 40},
                "descending": {"type": "boolean"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "required": ["model"],
            "additionalProperties": False,
        },
        kind="read",
        skill="datos",
    )
    def tool_search_records(self, args):
        name = args["model"]
        discovery = self.env["xtd.ai.discovery"]
        if not discovery._xtd_ai_model_allowed(name):
            raise XtdAiToolError(
                "validation",
                self.env._("Ese modelo no existe o no está disponible (%s).", name),
            )
        model = self.env[name]
        readable = {
            fname: field
            for fname, field in model._fields.items()
            if discovery._xtd_ai_field_allowed(model, field)
        }
        filterable = [n for n, f in readable.items() if f.store]
        common = self.env["xtd.ai.toolbox.common"]
        domain = [
            common._xtd_ai_count_filter(model, filterable, item)
            for item in args.get("filters") or []
        ]
        order = self._xtd_ai_search_order(args, filterable)
        shown = self._xtd_ai_search_fields(name, args, readable, discovery)
        limit = self._xtd_ai_limit(args.get("limit"))
        records = model.search(domain, limit=limit, order=order)
        if self.env["xtd.ai.record.registry"]._xtd_ai_is_external(name, records):
            self._xtd_ai_mark_external()
        total = model.search_count(domain) if len(records) >= limit else len(records)
        rows = [self._xtd_ai_search_row(rec, shown) for rec in records]
        data = self._xtd_ai_list(rows, total, limit)
        data["model"] = name
        return {"data": data, "records": records}

    def _xtd_ai_search_order(self, args, filterable):
        order_by = (args.get("order_by") or "").strip()
        if not order_by:
            return "id"
        if order_by not in filterable:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "No se puede ordenar por «%(field)s». Campos posibles: "
                    "%(allowed)s.",
                    field=order_by,
                    allowed=", ".join(filterable[:30]),
                ),
            )
        return f"{order_by} {'desc' if args.get('descending') else 'asc'}, id"

    def _xtd_ai_search_fields(self, name, args, readable, discovery):
        """Names of the fields to return: the requested ones or a short default
        (required and custom fields first)."""
        asked = [f for f in args.get("fields") or [] if isinstance(f, str)]
        unknown = [f for f in asked if f not in readable]
        if unknown:
            raise XtdAiToolError(
                "validation",
                self.env._(
                    "Campos no disponibles: %s. Usa describe_model.",
                    ", ".join(unknown),
                ),
            )
        if asked:
            return asked
        custom = discovery._xtd_ai_custom_field_names(name)
        simple = [
            n
            for n, f in readable.items()
            if f.store and f.type not in ("one2many", "many2many", "text")
            and n not in ("display_name",)
        ]
        simple.sort(key=lambda n: (n not in custom, not readable[n].required, n))
        return simple[:DEFAULT_RETURN_FIELDS]

    def _xtd_ai_search_row(self, record, shown):
        row = {"id": record.id, "name": self._xtd_ai_text(record.display_name)}
        for fname in shown:
            field = record._fields[fname]
            row[fname] = self._xtd_ai_search_value(record, field)
        return row

    def _xtd_ai_search_value(self, record, field):
        """One field value as JSON: free text is wrapped as untrusted data."""
        value = record[field.name]
        kind = field.type
        if kind in ("char", "text"):
            return self._xtd_ai_text(value)
        if kind == "many2one":
            if not value:
                return None
            return {"id": value.id, "name": self._xtd_ai_text(value.display_name)}
        if kind in ("one2many", "many2many"):
            return {"count": len(value)}
        if kind == "selection":
            if not value:
                return None
            labels = dict(field._description_selection(self.env))
            return {"key": value, "label": str(labels.get(value, value))[:60]}
        if kind in ("date", "datetime"):
            return value.isoformat() if value else None
        if kind in ("integer", "float", "monetary", "boolean"):
            return value
        return self._xtd_ai_text(value)
