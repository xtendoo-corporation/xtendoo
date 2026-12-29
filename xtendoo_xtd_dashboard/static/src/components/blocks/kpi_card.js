import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { useService } from "@web/core/utils/hooks";
import { formatCurrency } from "./utils";

const KPIS = {
    sales: {
        label: _t("Pedidos venta"),
        icon: "fa-shopping-bag",
        model: "sale.order",
        action: _t("Pedidos venta"),
        create: _t("Crear pedido de venta"),
        domain: [["state", "in", ["sale", "done"]]],
    },
    orders: {
        label: _t("Presupuestos"),
        icon: "fa-file-text-o",
        model: "sale.order",
        action: _t("Presupuestos"),
        create: _t("Crear presupuesto"),
        domain: [["state", "in", ["draft", "sent"]]],
    },
    purchase_orders: {
        label: _t("Compras"),
        icon: "fa-truck",
        model: "purchase.order",
        action: _t("Compras"),
        create: _t("Crear compra"),
        domain: [["state", "in", ["purchase", "done"]]],
    },
    invoiced: {
        label: _t("Facturado"),
        icon: "fa-file-text-o",
        model: "account.move",
        action: _t("Facturado"),
        create: _t("Crear factura"),
        domain: [["move_type", "in", ["out_invoice", "out_refund"]], ["state", "=", "posted"]],
        context: { default_move_type: "out_invoice" },
    },
};

export function calcTrend(current, previous) {
    // Sin datos en alguno de los dos tramos no hay comparación que mostrar.
    if (!current || !previous) {
        return null;
    }
    return Math.round(((current - previous) / Math.abs(previous)) * 1000) / 10;
}

export class KpiCard extends Component {
    static template = "xtendoo_xtd_dashboard.KpiCard";
    static props = { block: Object, data: Object };

    setup() {
        this.action = useService("action");
    }

    get key() {
        return this.props.block.config.kpi_key;
    }

    get spec() {
        return KPIS[this.key];
    }

    get kpi() {
        return this.props.data.summary.kpis[this.key];
    }

    get canCreate() {
        return this.props.data.summary.can_create[this.key];
    }

    get total() {
        return formatCurrency(this.kpi.total, this.props.data.summary.currency);
    }

    get trend() {
        // Lo facturado se compara por importe (los abonos restan); el resto por número.
        return this.key === "invoiced"
            ? calcTrend(this.kpi.total, this.kpi.previous_total)
            : calcTrend(this.kpi.value, this.kpi.previous_value);
    }

    get recent() {
        const currency = this.props.data.summary.currency;
        return (this.props.data.summary.recent[this.key] || []).map((item) => ({
            ...item,
            partnerName: item.partner_id ? item.partner_id[1] : "",
            amount: formatCurrency(item.amount_total, currency),
            date: item.date ? formatDate(deserializeDate(item.date)) : "",
        }));
    }

    open() {
        const { model, action, domain } = this.spec;
        this.action.doAction(
            { type: "ir.actions.act_window", res_model: model, name: action, domain, views: [[false, "list"], [false, "form"]] },
            { clearBreadcrumbs: true }
        );
    }

    onKeydown(ev) {
        if (ev.target === ev.currentTarget && ["Enter", " "].includes(ev.key)) {
            ev.preventDefault();
            this.open();
        }
    }

    create() {
        const { model, action, context } = this.spec;
        this.action.doAction(
            { type: "ir.actions.act_window", res_model: model, name: action, views: [[false, "form"]], context: context || {} },
            { clearBreadcrumbs: true }
        );
    }
}
