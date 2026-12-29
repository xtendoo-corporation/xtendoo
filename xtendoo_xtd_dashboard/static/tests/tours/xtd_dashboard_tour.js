import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("xtd_dashboard_tour", {
    url: "/odoo/action-xtendoo_xtd_dashboard.action_xtd_dashboard",
    steps: () => [
        // --- Dashboard: carga, edición, ocultar bloque y aviso de cambios sin guardar
        { trigger: ".o_xtd_dashboard .kpi-card" },
        {
            trigger: ".o_xtd_dashboard h2",
            run() {
                const greeting = document.querySelector(".o_xtd_dashboard h2").textContent.trim();
                if (/^Hola,?$/.test(greeting)) {
                    throw new Error("El saludo del dashboard debe incluir el nombre del usuario.");
                }
            },
        },
        { trigger: ".o_xtd_dashboard button:contains('Editar dashboard')", run: "click" },
        { trigger: ".xtd-dashboard-block-controls" },
        {
            trigger: ".xtd-dashboard-block-controls button[title='Ocultar bloque']",
            run: "click",
        },
        { trigger: ".xtd-dashboard-block-hidden" },
        { trigger: ".o_xtd_dashboard .badge:contains('Cambios sin guardar')" },
        {
            // Arrastrar el primer bloque a la mitad derecha del tercero: debe
            // quedar detrás de él y el resto desplazarse.
            trigger: ".o_xtd_dashboard [data-block-key]",
            run() {
                const keys = () => [...document.querySelectorAll(".o_xtd_dashboard [data-block-key]")]
                    .map((el) => el.dataset.blockKey);
                const before = keys();
                const row = document.querySelector(".o_xtd_dashboard [data-block-key]").parentElement;
                const first = document.querySelector(".o_xtd_dashboard [data-block-key] .xtd-dashboard-block-controls");
                const target = document.querySelectorAll(".o_xtd_dashboard [data-block-key]")[2];
                const rect = target.getBoundingClientRect();
                const dataTransfer = new DataTransfer();
                const fire = (el, type) => el.dispatchEvent(new DragEvent(type, {
                    bubbles: true,
                    cancelable: true,
                    dataTransfer,
                    clientX: rect.right - 5,
                    clientY: rect.top + rect.height / 2,
                }));
                fire(first, "dragstart");
                fire(row, "dragover");
                fire(row, "drop");
                fire(first, "dragend");
                window.__xtdDragBefore = before;
            },
        },
        {
            trigger: ".o_xtd_dashboard [data-block-key]",
            run() {
                const after = [...document.querySelectorAll(".o_xtd_dashboard [data-block-key]")]
                    .map((el) => el.dataset.blockKey);
                const before = window.__xtdDragBefore;
                if (after.join() === before.join()) {
                    throw new Error("Arrastrar un bloque no ha cambiado el orden.");
                }
                if (after[2] !== before[0]) {
                    throw new Error(`El bloque arrastrado debía quedar detrás del tercero: ${after}`);
                }
            },
        },
        { trigger: ".o_xtd_dashboard button:contains('Cancelar')", run: "click" },
        { trigger: ".modal .btn-primary", run: "click" },
        { trigger: ".o_xtd_dashboard:not(:has(.xtd-dashboard-block-controls))" },
        // --- Quitar un bloque, volver a añadirlo y guardar
        { trigger: ".o_xtd_dashboard button:contains('Editar dashboard')", run: "click" },
        {
            trigger: "[data-block-key='pending_activities'] button[title='Quitar bloque']",
            run: "click",
        },
        { trigger: ".o_xtd_dashboard:not(:has([data-block-key='pending_activities']))" },
        { trigger: "button[data-add-block]", run: "click" },
        { trigger: ".o_xtd_dashboard_add_menu [data-block='pending_activities']", run: "click" },
        { trigger: "[data-block-key='pending_activities'] .activity-item, [data-block-key='pending_activities'] .fa-check-circle-o" },
        { trigger: ".o_xtd_dashboard button:contains('Guardar dashboard')", run: "click" },
        { trigger: ".o_xtd_dashboard:not(:has(.xtd-dashboard-block-controls)) [data-block-key='pending_activities']" },
    ],
});
