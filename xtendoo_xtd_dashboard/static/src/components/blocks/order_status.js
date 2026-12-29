import { Component, onWillStart, useEffect, useRef } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { cssVar } from "./utils";

export class OrderStatus extends Component {
    static template = "xtendoo_xtd_dashboard.OrderStatus";
    static props = { block: Object, data: Object };

    setup() {
        this.canvas = useRef("canvas");
        onWillStart(() =>
            loadBundle("web.chartjs_lib").catch((error) => console.warn("No se pudo cargar Chart.js:", error))
        );
        useEffect(
            () => {
                const chart = this.renderChart();
                return () => chart?.destroy();
            },
            () => [this.statuses]
        );
    }

    get statuses() {
        return this.props.data.summary.order_status;
    }

    get total() {
        return this.statuses.reduce((sum, status) => sum + status.count, 0);
    }

    renderChart() {
        const canvas = this.canvas.el;
        if (!window.Chart || !canvas || !this.statuses.length) {
            return null;
        }
        return new window.Chart(canvas.getContext("2d"), {
            type: "doughnut",
            data: {
                labels: this.statuses.map((s) => s.label),
                datasets: [{
                    data: this.statuses.map((s) => s.count),
                    // Mismos colores que los puntos de la leyenda (dashboard.scss).
                    backgroundColor: this.statuses.map((s) => cssVar(canvas, `--xtdd-status-${s.state}`, "#6c757d")),
                    borderColor: getComputedStyle(canvas.closest(".card")).backgroundColor,
                    borderWidth: 3,
                    hoverOffset: 8,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "72%",
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: "#151515",
                        padding: 10,
                        cornerRadius: 8,
                        callbacks: { label: (ctx) => ` ${ctx.parsed} ${_t("pedidos")}` },
                    },
                },
            },
        });
    }
}
