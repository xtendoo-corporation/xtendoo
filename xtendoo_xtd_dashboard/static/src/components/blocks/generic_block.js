import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { formatCurrency, toLocalDate } from "./utils";

const MONEY_FIELD = /(^|_)(amount|price|total|subtotal|balance|debit|credit|cost|revenue|margin)(_|$)/;
const STATE_CLASSES = {
    "xtd-state-draft": ["draft", "new", "open"],
    "xtd-state-pending": ["sent", "waiting", "pending"],
    "xtd-state-done": ["sale", "done", "paid", "posted", "confirmed", "purchase"],
    "xtd-state-cancel": ["cancel", "cancelled", "rejected"],
    "xtd-state-closed": ["close", "closed"],
};
const ACCENTS = ["sales", "orders", "invoiced", "purchase_orders"];

/** Listas, kanban y calendario definidos solo con la configuración del bloque. */
export class GenericBlock extends Component {
    static template = "xtendoo_xtd_dashboard.GenericBlock";
    static props = { block: Object, data: Object };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ records: [] });
        onWillStart(() => this.load());
    }

    get config() {
        return this.props.block.config || {};
    }

    get fields() {
        return this.config.fields?.length ? this.config.fields : ["display_name"];
    }

    get typeLabel() {
        const labels = { generic_calendar: _t("Calendario"), generic_kanban: _t("Kanban") };
        return labels[this.props.block.component] || _t("Lista");
    }

    get domain() {
        const today = toLocalDate(new Date());
        return (this.config.domain || []).map((term) =>
            Array.isArray(term) ? term.map((value) => (value === "__today__" ? today : value)) : term
        );
    }

    async load() {
        const { currency_field: currencyField, date_field: dateField, limit } = this.config;
        const fields = currencyField ? [...this.fields, currencyField] : this.fields;
        try {
            this.state.records = await this.orm.searchRead(this.props.block.model, this.domain, fields, {
                limit: limit || 5,
                order: dateField ? `${dateField} desc` : "id desc",
            });
        } catch (error) {
            console.warn(`No se pudo cargar el bloque ${this.props.block.key}:`, error);
            this.state.records = [];
        }
    }

    open(record) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: this.props.block.model,
            res_id: record.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    label(field) {
        return this.config.field_labels?.[field] || field;
    }

    type(field) {
        return this.config.field_types?.[field] || "";
    }

    format(record, field) {
        const value = record[field];
        if (Array.isArray(value)) {
            return value[1] || "";
        }
        if (value === false || value === null || value === undefined) {
            return "";
        }
        if (typeof value === "number" && (this.type(field) === "monetary" || MONEY_FIELD.test(field))) {
            // Cada importe en la moneda de su registro, no en la de la empresa.
            const currency = record[this.config.currency_field]?.[1] || this.props.data.summary.currency;
            return formatCurrency(value, currency);
        }
        return value;
    }

    title(record) {
        return this.format(record, this.fields[0]) || record.display_name || `#${record.id}`;
    }

    fieldClass(field) {
        const type = this.type(field);
        const classes = { monetary: "xtd-field-monetary", many2one: "xtd-field-partner", date: "xtd-field-date", datetime: "xtd-field-date" };
        return classes[type] || "";
    }

    stateClass(value) {
        const raw = String((Array.isArray(value) ? value[0] : value) || "").toLowerCase();
        return Object.keys(STATE_CLASSES).find((name) => STATE_CLASSES[name].includes(raw)) || "";
    }

    accent(index) {
        return ACCENTS[index % ACCENTS.length];
    }
}
