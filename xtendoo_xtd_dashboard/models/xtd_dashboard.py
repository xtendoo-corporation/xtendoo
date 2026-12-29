# -*- coding: utf-8 -*-

from datetime import datetime, time

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class XtdDashboardBlock(models.Model):
    _name = "xtd.dashboard.block"
    _description = "Xtd Dashboard Block"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    technical_key = fields.Char(required=True, index=True)
    block_type = fields.Selection(
        selection=[
            ("kpi_grid", "KPI Grid"),
            ("chart", "Chart"),
            ("list", "List"),
            ("status", "Status"),
            ("custom", "Custom"),
        ],
        required=True,
        default="custom",
    )
    component = fields.Char(
        required=True,
        help="Frontend component key used by the Xtd dashboard OWL renderer.",
    )
    model_name = fields.Char()
    action_xmlid = fields.Char()
    default_size = fields.Selection(
        selection=[
            ("small", "Small"),
            ("medium", "Medium"),
            ("large", "Large"),
            ("full", "Full Width"),
        ],
        required=True,
        default="medium",
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    config = fields.Json(default=dict)

    _technical_key_unique = models.Constraint(
        "UNIQUE(technical_key)",
        "The technical key of a dashboard block must be unique.",
    )


class XtdDashboardLayoutMixin(models.AbstractModel):
    _name = "xtd.dashboard.layout.mixin"
    _description = "Xtd Dashboard Layout Mixin"

    block_id = fields.Many2one(
        "xtd.dashboard.block",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    size = fields.Selection(
        selection=[
            ("small", "Small"),
            ("medium", "Medium"),
            ("large", "Large"),
            ("full", "Full Width"),
        ],
        required=True,
        default="medium",
    )
    visible = fields.Boolean(default=True)
    config = fields.Json(default=dict)


class XtdDashboardLayout(models.Model):
    _name = "xtd.dashboard.layout"
    _inherit = "xtd.dashboard.layout.mixin"
    _description = "Xtd Global Dashboard Layout"
    _order = "sequence, id"


class XtdDashboardUserLayout(models.Model):
    _name = "xtd.dashboard.user.layout"
    _inherit = "xtd.dashboard.layout.mixin"
    _description = "Xtd User Dashboard Layout"
    _order = "sequence, id"

    user_id = fields.Many2one(
        "res.users",
        required=True,
        index=True,
        ondelete="cascade",
    )

    _user_block_unique = models.Constraint(
        "UNIQUE(user_id, block_id)",
        "A user dashboard can only contain a block once.",
    )


class XtdDashboardService(models.AbstractModel):
    _name = "xtd.dashboard.service"
    _description = "Xtd Dashboard Service"

    @api.model
    def get_dashboard_layout(self):
        self._check_internal_user()
        user = self.env.user
        use_custom = bool(user.xtd_use_custom_dashboard)
        can_edit_global = user.has_group("base.group_system")
        layout_model = "xtd.dashboard.user.layout" if use_custom else "xtd.dashboard.layout"
        domain = [("visible", "=", True), ("block_id.active", "=", True)]
        if use_custom:
            domain.append(("user_id", "=", user.id))

        layout_lines = self.env[layout_model].sudo().search(domain)
        if use_custom and not layout_lines:
            # Dashboard personalizado todavía sin líneas propias: se parte del
            # diseño global, pero el modo sigue siendo "user" para que el
            # usuario pueda editarlo y guardar su primera versión. (Antes se
            # pasaba a modo global y un usuario no administrador perdía el
            # botón de editar: nunca podía crear su dashboard.)
            layout_lines = self.env["xtd.dashboard.layout"].sudo().search([
                ("visible", "=", True),
                ("block_id.active", "=", True),
            ])

        lines = layout_lines.filtered(lambda line: self._block_is_available(line.block_id))
        can_edit = use_custom or can_edit_global
        return {
            "mode": "user" if use_custom else "global",
            "can_customize": use_custom,
            "can_edit": can_edit,
            "can_edit_global": can_edit_global,
            "blocks": [self._format_layout_line(line) for line in lines],
            "available_blocks": self._available_blocks(lines.block_id) if can_edit else [],
        }

    def _block_model(self, block):
        """Modelo del que se alimenta un bloque (las tarjetas KPI lo deducen de su clave)."""
        spec = self._KPI_SPECS.get((block.config or {}).get("kpi_key"))
        return spec["model"] if spec else block.model_name

    def _block_is_available(self, block):
        """El módulo del bloque está instalado y el usuario puede leerlo."""
        model_name = self._block_model(block)
        return not model_name or (model_name in self.env and self.env[model_name].has_access("read"))

    def _available_blocks(self, used_blocks):
        """Bloques que se pueden añadir: activos, legibles y aún sin colocar."""
        blocks = self.env["xtd.dashboard.block"].sudo().search([("id", "not in", used_blocks.ids)])
        return [self._format_block(block) for block in blocks if self._block_is_available(block)]

    def _format_block(self, block, line=None):
        config = {}
        config.update(block.config or {})
        config.update((line and line.config) or {})
        return {
            "id": line.id if line else False,
            "block_id": block.id,
            "key": block.technical_key,
            "name": block.name,
            "type": block.block_type,
            "component": block.component,
            "model": block.model_name,
            "action_xmlid": block.action_xmlid,
            "size": (line and line.size) or block.default_size,
            "sequence": line.sequence if line else block.sequence,
            "config": self._with_field_labels(block.model_name, config),
        }

    def _format_layout_line(self, line):
        return self._format_block(line.block_id, line)

    def _check_internal_user(self):
        """El dashboard es del backend: portal y público no pueden tocarlo."""
        if not self.env.user._is_internal():
            raise AccessError(self.env._("Only internal users can change the dashboard."))

    @api.model
    def _sanitize_layout_blocks(self, blocks):
        """Deja solo lo que el cliente puede decidir: qué bloques, en qué orden,
        con qué tamaño y si están ocultos.

        El cliente recibe la configuración ya fusionada (bloque + línea +
        etiquetas) y la devolvía entera: se guardaba congelada en la línea y
        tapaba cualquier cambio posterior del bloque. Además un tamaño o un
        bloque inválidos acababan en un error 500.
        """
        sizes = {key for key, _label in self.env["xtd.dashboard.layout"]._fields["size"].selection}
        try:
            requested_ids = [int(block_data["block_id"]) for block_data in blocks]
        except (KeyError, TypeError, ValueError):
            raise ValidationError(self.env._("Invalid dashboard layout."))
        valid_ids = set(
            self.env["xtd.dashboard.block"].sudo().search([("id", "in", requested_ids)]).ids
        )
        sanitized = []
        seen = set()
        for block_id, block_data in zip(requested_ids, blocks):
            if block_id not in valid_ids or block_id in seen:
                continue
            seen.add(block_id)
            size = block_data.get("size")
            config = block_data.get("config")
            hidden = bool(config.get("hidden")) if isinstance(config, dict) else False
            sanitized.append({
                "block_id": block_id,
                "size": size if size in sizes else "medium",
                "config": {"hidden": True} if hidden else {},
            })
        return sanitized

    @api.model
    def save_dashboard_layout(self, blocks):
        self._check_internal_user()
        user = self.env.user
        use_custom = bool(user.xtd_use_custom_dashboard)
        if not use_custom and not user.has_group("base.group_system"):
            return self.get_dashboard_layout()
        blocks = self._sanitize_layout_blocks(blocks or [])
        if not blocks:
            return self.get_dashboard_layout()
        layout_model = self.env["xtd.dashboard.user.layout" if use_custom else "xtd.dashboard.layout"].sudo()
        domain = [("user_id", "=", user.id)] if use_custom else []
        existing_lines = layout_model.search(domain)
        existing_by_block_id = {line.block_id.id: line for line in existing_lines}

        visible_block_ids = set()
        for index, block_data in enumerate(blocks):
            block_id = block_data["block_id"]
            visible_block_ids.add(block_id)
            vals = {
                "sequence": (index + 1) * 10,
                "size": block_data["size"],
                "visible": True,
                "config": block_data["config"],
            }
            line = existing_by_block_id.get(block_id)
            if line:
                line.write(vals)
            else:
                create_vals = {
                    **vals,
                    "block_id": block_id,
                }
                if use_custom:
                    create_vals["user_id"] = user.id
                layout_model.create(create_vals)

        # Los bloques que este usuario no puede ver (sin el módulo o sin
        # permisos) no viajan al navegador: no se pueden dar por quitados.
        lines_to_hide = existing_lines.filtered(
            lambda line: line.block_id.id not in visible_block_ids
            and self._block_is_available(line.block_id)
        )
        if lines_to_hide:
            lines_to_hide.write({"visible": False})

        return self.get_dashboard_layout()

    # ------------------------------------------------------------------
    # Resumen (KPIs, últimos elementos y estado de pedidos) en una sola llamada
    # ------------------------------------------------------------------
    _KPI_SPECS = {
        "sales": {
            "model": "sale.order",
            "domain": [("state", "in", ["sale", "done"])],
            "date_field": "date_order",
            "is_datetime": True,
            "amount_field": "amount_total",
            "currency_field": "currency_id",
        },
        "orders": {
            "model": "sale.order",
            "domain": [("state", "in", ["draft", "sent"])],
            "date_field": "date_order",
            "is_datetime": True,
            "amount_field": "amount_total",
            "currency_field": "currency_id",
        },
        "purchase_orders": {
            "model": "purchase.order",
            "domain": [("state", "in", ["purchase", "done"])],
            "date_field": "date_order",
            "is_datetime": True,
            "amount_field": "amount_total",
            "currency_field": "currency_id",
        },
        "invoiced": {
            "model": "account.move",
            # Los abonos restan: amount_total_signed ya los trae en negativo.
            "domain": [("move_type", "in", ["out_invoice", "out_refund"]), ("state", "=", "posted")],
            # ...pero no cuentan como facturas emitidas.
            "count_only": ("move_type", "out_invoice"),
            "date_field": "invoice_date",
            "is_datetime": False,
            "amount_field": "amount_total_signed",
            "currency_field": "company_currency_id",
        },
    }

    @api.model
    def get_dashboard_summary(self, period="month"):
        """Devuelve todo lo que necesitan las tarjetas KPI del dashboard.

        Los importes se agregan en servidor y se convierten a la moneda de la
        empresa activa. Los registros se filtran por las empresas
        seleccionadas (``allowed_company_ids`` del contexto) mediante las
        reglas de registro habituales.
        """
        if period not in ("week", "month", "year"):
            period = "month"
        ranges = self._period_ranges(period)
        company = self.env.company
        kpis = {}
        recent = {}
        can_create = {}
        for key, spec in self._KPI_SPECS.items():
            if spec["model"] not in self.env or not self.env[spec["model"]].has_access("read"):
                continue
            current = self._kpi_totals(spec, ranges["current"])
            previous = self._kpi_totals(spec, ranges["previous_to_date"])
            kpis[key] = {
                "value": current["count"],
                "previous_value": previous["count"],
                "total": current["total"],
                "previous_total": previous["total"],
            }
            recent[key] = self._recent_records(spec, ranges["current"])
            can_create[key] = self.env[spec["model"]].has_access("create")
        return {
            "kpis": kpis,
            "recent": recent,
            "can_create": can_create,
            "order_status": self._order_status(),
            "currency": company.currency_id.name,
        }

    @api.model
    def _period_ranges(self, period):
        """Rangos [inicio, fin) del periodo actual y del anterior, en fechas locales."""
        today = fields.Date.context_today(self)
        if period == "week":
            start = today - relativedelta(days=today.weekday())
            end = start + relativedelta(days=7)
            prev_start = start - relativedelta(days=7)
        elif period == "year":
            start = today.replace(month=1, day=1)
            end = start + relativedelta(years=1)
            prev_start = start - relativedelta(years=1)
        else:
            start = today.replace(day=1)
            end = start + relativedelta(months=1)
            prev_start = start - relativedelta(months=1)
        # Para comparar en igualdad: del periodo anterior solo los mismos días
        # que ya han transcurrido del actual.
        elapsed_end = prev_start + (today - start) + relativedelta(days=1)
        return {
            "current": (start, end),
            "previous": (prev_start, start),
            "previous_to_date": (prev_start, min(elapsed_end, start)),
        }

    @api.model
    def _local_day_start_utc(self, day):
        """Medianoche local del usuario para ``day``, como datetime UTC naive."""
        tz = pytz.timezone(self.env.context.get("tz") or self.env.user.tz or "UTC")
        local_midnight = tz.localize(datetime.combine(day, time.min))
        return local_midnight.astimezone(pytz.utc).replace(tzinfo=None)

    @api.model
    def _kpi_period_domain(self, spec, date_range):
        start, end = date_range
        if spec["is_datetime"]:
            start, end = self._local_day_start_utc(start), self._local_day_start_utc(end)
        return list(spec["domain"]) + [
            (spec["date_field"], ">=", start),
            (spec["date_field"], "<", end),
        ]

    @api.model
    def _to_company_currency(self, amount, currency):
        company = self.env.company
        if not amount or not currency or currency == company.currency_id:
            return amount or 0.0
        return currency._convert(amount, company.currency_id, company, fields.Date.context_today(self))

    @api.model
    def _kpi_totals(self, spec, date_range):
        Model = self.env[spec["model"]]
        count_field, count_value = spec.get("count_only", (None, None))
        groupby = [spec["currency_field"]] + ([count_field] if count_field else [])
        groups = Model._read_group(
            self._kpi_period_domain(spec, date_range),
            groupby,
            ["__count", f"{spec['amount_field']}:sum"],
        )
        count = 0
        total = 0.0
        for group in groups:
            currency, group_count, amount = group[0], group[-2], group[-1]
            if not count_field or group[1] == count_value:
                count += group_count
            total += self._to_company_currency(amount, currency)
        return {"count": count, "total": total}

    @api.model
    def _recent_records(self, spec, date_range, limit=3):
        Model = self.env[spec["model"]]
        records = Model.search(
            self._kpi_period_domain(spec, date_range),
            limit=limit,
            order=f"{spec['date_field']} desc, id desc",
        )
        result = []
        for record in records:
            record_date = record[spec["date_field"]]
            if spec["is_datetime"] and record_date:
                record_date = fields.Datetime.context_timestamp(self, record_date).date()
            amount = record[spec["amount_field"]]
            result.append({
                "id": record.id,
                "name": record.display_name,
                "partner_id": [record.partner_id.id, record.partner_id.display_name] if record.partner_id else False,
                "amount_total": self._to_company_currency(amount, record[spec["currency_field"]]),
                "date": fields.Date.to_string(record_date) if record_date else "",
            })
        return result

    # ------------------------------------------------------------------
    # Gráfico "Presupuestos vs Pedidos" y top de productos
    # ------------------------------------------------------------------
    @api.model
    def get_sales_chart(self, period="year"):
        """Nº de presupuestos y de pedidos por tramo del periodo actual.

        Devuelve ``{"quotations": {clave: n}, "orders": {clave: n}}`` con
        claves ``AAAA-MM`` (año) o ``AAAA-MM-DD`` (semana y mes), en la zona
        horaria del usuario. Se agrupa en base de datos: antes el navegador
        descargaba hasta 10.000 pedidos para contarlos, y con más pedidos el
        gráfico salía truncado sin avisar.
        """
        result = {"quotations": {}, "orders": {}}
        if "sale.order" not in self.env or not self.env["sale.order"].has_access("read"):
            return result
        start, end = self._period_ranges(period)["current"]
        by_month = period == "year"
        tz_name = self.env.context.get("tz") or self.env.user.tz or "UTC"
        groups = self.env["sale.order"].with_context(tz=tz_name)._read_group(
            [
                ("date_order", ">=", self._local_day_start_utc(start)),
                ("date_order", "<", self._local_day_start_utc(end)),
                ("state", "in", ("draft", "sent", "sale", "done")),
            ],
            ["date_order:month" if by_month else "date_order:day", "state"],
            ["__count"],
        )
        key_format = "%Y-%m" if by_month else "%Y-%m-%d"
        for bucket, state, count in groups:
            if not bucket:
                continue
            series = result["orders" if state in ("sale", "done") else "quotations"]
            key = bucket.strftime(key_format)
            series[key] = series.get(key, 0) + count
        return result

    @api.model
    def get_top_products(self, period="month", limit=5):
        """Productos más vendidos del periodo, por unidades.

        El importe se convierte a la moneda de la empresa línea a línea de
        moneda (igual que los KPI): antes se sumaban importes de monedas
        distintas tal cual.
        """
        if "sale.order.line" not in self.env or not self.env["sale.order.line"].has_access("read"):
            return []
        start, end = self._period_ranges(period)["current"]
        groups = self.env["sale.order.line"]._read_group(
            [
                ("state", "in", ("sale", "done")),
                ("product_id", "!=", False),
                ("display_type", "=", False),
                ("order_id.date_order", ">=", self._local_day_start_utc(start)),
                ("order_id.date_order", "<", self._local_day_start_utc(end)),
            ],
            ["product_id", "currency_id"],
            ["product_uom_qty:sum", "price_subtotal:sum"],
        )
        totals = {}
        for product, currency, qty, amount in groups:
            entry = totals.setdefault(product, {"qty": 0.0, "amount": 0.0})
            entry["qty"] += qty or 0.0
            entry["amount"] += self._to_company_currency(amount, currency)
        ranked = sorted(totals.items(), key=lambda item: (-item[1]["qty"], item[0].id))
        return [
            {
                "id": product.id,
                "name": product.display_name,
                "qty": values["qty"],
                "amount": values["amount"],
            }
            for product, values in ranked[: max(int(limit or 0), 0) or 5]
        ]

    @api.model
    def _order_status(self):
        if "sale.order" not in self.env or not self.env["sale.order"].has_access("read"):
            return []
        SaleOrder = self.env["sale.order"]
        labels = dict(SaleOrder._fields["state"]._description_selection(self.env))
        order = list(labels)
        groups = [
            (state, count)
            for state, count in SaleOrder._read_group([], ["state"], ["__count"])
            if count
        ]
        groups.sort(key=lambda group: order.index(group[0]) if group[0] in order else len(order))
        return [
            {"state": state, "count": count, "label": labels.get(state, state)}
            for state, count in groups
        ]

    def _with_field_labels(self, model_name, config):
        config = dict(config or {})
        field_names = config.get("fields") or []
        if not model_name or model_name not in self.env or not field_names:
            return config
        fields_info = self.env[model_name].fields_get(field_names)
        config["field_labels"] = {
            field_name: fields_info.get(field_name, {}).get("string") or field_name
            for field_name in field_names
        }
        config["field_types"] = {
            field_name: fields_info.get(field_name, {}).get("type")
            for field_name in field_names
        }
        if "monetary" in config["field_types"].values() and "currency_id" in self.env[model_name]._fields:
            config["currency_field"] = "currency_id"
        return config

