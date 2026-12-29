import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { PeriodButtons } from "./period_buttons";
import { cssVar, toLocalDate } from "./utils";

const { DateTime } = luxon;

/** Tramos (clave del servidor y etiqueta) del periodo en curso. */
function buckets(period) {
    const now = DateTime.local();
    if (period === "year") {
        return Array.from({ length: 12 }, (_, i) => {
            const month = now.startOf("year").plus({ months: i });
            return { key: month.toFormat("yyyy-MM"), label: month.toFormat("LLL yyyy") };
        });
    }
    const start = now.startOf(period);
    const length = period === "week" ? 7 : now.daysInMonth;
    return Array.from({ length }, (_, i) => {
        const day = start.plus({ days: i });
        return {
            key: toLocalDate(day.toJSDate()),
            label: period === "week" ? day.toFormat("ccc d") : String(day.day),
        };
    });
}

export class SalesChart extends Component {
    static template = "xtendoo_xtd_dashboard.SalesChart";
    static components = { PeriodButtons };
    static props = { block: Object, data: Object };

    setup() {
        this.orm = useService("orm");
        this.canvas = useRef("canvas");
        this.requests = new KeepLast();
        this.state = useState({ period: "year", labels: [], quotations: [], orders: [] });

        onWillStart(() => Promise.all([
            loadBundle("web.chartjs_lib").catch((error) => console.warn("No se pudo cargar Chart.js:", error)),
            this.load(),
        ]));
        useEffect(
            () => {
                const chart = this.renderChart();
                return () => chart?.destroy();
            },
            () => [this.state.labels, this.state.quotations, this.state.orders]
        );
    }

    async load() {
        const period = this.state.period;
        let result = { quotations: {}, orders: {} };
        try {
            result = await this.requests.add(
                this.orm.call("xtd.dashboard.service", "get_sales_chart", [period])
            );
        } catch (error) {
            console.warn("No se pudo cargar el gráfico de ventas:", error);
        }
        const slots = buckets(period);
        this.state.labels = slots.map((slot) => slot.label);
        this.state.quotations = slots.map((slot) => result.quotations[slot.key] || 0);
        this.state.orders = slots.map((slot) => result.orders[slot.key] || 0);
    }

    onChangePeriod(period) {
        this.state.period = period;
        return this.load();
    }

    get summary() {
        const sum = (values) => values.reduce((a, b) => a + b, 0);
        const quotations = sum(this.state.quotations);
        const orders = sum(this.state.orders);
        const total = quotations + orders;
        return { quotations, orders, conversion: total ? `${Math.round((orders / total) * 100)}%` : "—" };
    }

    renderChart() {
        const canvas = this.canvas.el;
        if (!window.Chart || !canvas || !this.state.labels.length) {
            return null;
        }
        const Chart = window.Chart;
        const orange = cssVar(canvas, "--xtdd-accent", "#f45700");
        const muted = cssVar(canvas, "--xtdd-muted", "#8b8790");
        const line = cssVar(canvas, "--xtdd-line", "#dedbd6");
        const bar = { borderRadius: 6, borderSkipped: false };
        // Barras agrupadas: con pocos datos una curva suavizada inventa picos y valles.
        return new Chart(canvas.getContext("2d"), {
            type: "bar",
            data: {
                labels: [...this.state.labels],
                datasets: [
                    {
                        ...bar,
                        label: _t("Presupuestos"),
                        data: [...this.state.quotations],
                        backgroundColor: cssVar(canvas, "--xtdd-series-secondary", "rgba(244, 87, 0, 0.28)"),
                    },
                    {
                        ...bar,
                        label: _t("Pedidos de venta"),
                        data: [...this.state.orders],
                        backgroundColor: orange,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches
                    ? false
                    : { duration: 700, easing: "easeOutCubic" },
                categoryPercentage: 0.75,
                barPercentage: 0.9,
                maxBarThickness: 22,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        position: "top",
                        align: "end",
                        labels: { usePointStyle: true, pointStyle: "rectRounded", boxWidth: 8, padding: 16, font: { size: 11 }, color: muted },
                    },
                    tooltip: { backgroundColor: "#151515", padding: 10, cornerRadius: 8 },
                },
                scales: {
                    x: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 10 }, color: muted } },
                    y: {
                        beginAtZero: true,
                        border: { display: false },
                        grid: { color: line },
                        ticks: { font: { size: 10 }, color: muted, precision: 0 },
                    },
                },
            },
        });
    }
}
