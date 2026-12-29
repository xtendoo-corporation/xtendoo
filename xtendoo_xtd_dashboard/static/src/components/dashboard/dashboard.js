import { Component, onWillStart, onWillDestroy, onPatched, useExternalListener, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { Activities } from "../blocks/activities";
import { GenericBlock } from "../blocks/generic_block";
import { KpiCard } from "../blocks/kpi_card";
import { OrderStatus } from "../blocks/order_status";
import { SalesChart } from "../blocks/sales_chart";
import { TopProducts } from "../blocks/top_products";

const BLOCK_COMPONENTS = {
    single_kpi: KpiCard,
    sales_chart: SalesChart,
    order_status: OrderStatus,
    pending_activities: Activities,
    top_products: TopProducts,
    generic_list: GenericBlock,
    generic_calendar: GenericBlock,
    generic_kanban: GenericBlock,
};

const SIZE_CLASSES = {
    small: "col-12 col-md-6 col-xl-3",
    medium: "col-12 col-lg-4",
    large: "col-12 col-lg-8",
    full: "col-12",
};

const emptySummary = () => ({ kpis: {}, recent: {}, can_create: {}, order_status: [], currency: "EUR" });

export class XtdDashboard extends Component {
    static template = "xtendoo_xtd_dashboard.XtdDashboard";
    static components = { Dropdown, DropdownItem };
    static props = ["*"];

    setup() {
        this.action = useService("action");
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.userFirstName = (user.name || "").split(" ")[0];
        this.blocksRef = useRef("blocks");

        this.state = useState({
            loading: true,
            error: false,
            // Animación de entrada de las tarjetas: solo en la primera carga.
            intro: true,
            summary: emptySummary(),
            layout: { can_edit: false, blocks: [], available_blocks: [] },
            editingLayout: false,
            draftBlocks: [],
            draggingKey: null,
            dropTargetKey: null,
            dropPosition: "before",
            dropVertical: false,
        });

        // Aviso nativo del navegador si se cierra o recarga con cambios sin guardar.
        useExternalListener(window, "beforeunload", (ev) => {
            if (this.isLayoutDirty) {
                ev.preventDefault();
                ev.returnValue = "";
            }
        });

        onWillStart(() => this.load());
        onPatched(() => this._playFlip());
        onWillDestroy(() => browser.clearTimeout(this.introTimeout));
    }

    async load() {
        try {
            const [layout, summary] = await Promise.all([
                this.orm.call("xtd.dashboard.service", "get_dashboard_layout", []),
                this.orm.call("xtd.dashboard.service", "get_dashboard_summary", ["month"]),
            ]);
            this.state.layout = layout;
            this.state.summary = summary;
        } catch (error) {
            console.error("Error al cargar datos del dashboard:", error);
            this.state.error = true;
        }
        this.state.loading = false;
        this.introTimeout = browser.setTimeout(() => { this.state.intro = false; }, 1500);
    }

    get editingLayout() {
        return this.state.editingLayout;
    }

    get canEditLayout() {
        return !!this.state.layout.can_edit;
    }

    get dashboardBlocks() {
        const blocks = this.state.editingLayout
            ? this.state.draftBlocks
            : this.state.layout.blocks.filter((block) => !block.config?.hidden);
        return blocks.filter((block) => this.getBlockComponent(block));
    }

    /** Bloques que se pueden añadir: los disponibles y los quitados en esta edición. */
    get addableBlocks() {
        const used = new Set(this.state.draftBlocks.map((block) => block.key));
        return [...this.state.layout.blocks, ...this.state.layout.available_blocks]
            .filter((block) => !used.has(block.key) && this.getBlockComponent(block))
            .sort((a, b) => a.name.localeCompare(b.name));
    }

    getBlockComponent(block) {
        if (block.component === "single_kpi" && !this.state.summary.kpis[block.config?.kpi_key]) {
            return null;
        }
        return BLOCK_COMPONENTS[block.component];
    }

    openNew(model, context = {}) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            views: [[false, "form"]],
            target: "current",
            context,
        });
    }

    newOrder() {
        this.openNew("sale.order");
    }

    newInvoice() {
        this.openNew("account.move", { default_move_type: "out_invoice" });
    }

    getBlockClass(block) {
        let classes = SIZE_CLASSES[block.size] || SIZE_CLASSES.medium;
        if (this.state.editingLayout) {
            classes += " xtd-dashboard-editable-block";
        }
        if (block.config?.hidden) {
            classes += " xtd-dashboard-block-hidden";
        }
        if (this.state.draggingKey === block.key) {
            classes += " xtd-dashboard-block-dragging";
        }
        if (this.state.dropTargetKey === block.key && this.state.draggingKey !== block.key) {
            classes += ` xtd-dashboard-block-drop-${this.state.dropPosition}`;
            if (this.state.dropVertical) {
                classes += " xtd-dashboard-block-drop-vertical";
            }
        }
        return classes;
    }

    getBlockVisibilityTitle(block) {
        return block.config?.hidden ? _t("Mostrar bloque") : _t("Ocultar bloque");
    }

    _cloneBlocks(blocks) {
        return blocks.map((block) => ({ ...block, config: { ...(block.config || {}) } }));
    }

    startLayoutEdition() {
        if (!this.canEditLayout) {
            return;
        }
        this.state.draftBlocks = this._cloneBlocks(this.state.layout.blocks);
        this.state.editingLayout = true;
    }

    // Qué bloques, en qué orden, tamaño y visibilidad: lo que se puede cambiar.
    _layoutSignature(blocks) {
        return JSON.stringify(blocks.map((block) => [block.key, block.size || "medium", !!block.config?.hidden]));
    }

    get isLayoutDirty() {
        return this.state.editingLayout
            && this._layoutSignature(this.state.draftBlocks) !== this._layoutSignature(this.state.layout.blocks);
    }

    addBlock(block) {
        this.state.draftBlocks = [...this.state.draftBlocks, ...this._cloneBlocks([block])];
    }

    removeBlock(block) {
        this.state.draftBlocks = this.state.draftBlocks.filter((candidate) => candidate.key !== block.key);
    }

    _closeLayoutEdition() {
        this.state.draftBlocks = [];
        this.state.draggingKey = null;
        this.state.dropTargetKey = null;
        this.state.editingLayout = false;
    }

    cancelLayoutEdition() {
        if (!this.isLayoutDirty) {
            this._closeLayoutEdition();
            return;
        }
        this.dialog.add(ConfirmationDialog, {
            title: _t("Cambios sin guardar"),
            body: _t("Si cancelas se perderán los cambios hechos en el dashboard."),
            confirmLabel: _t("Descartar cambios"),
            confirm: () => this._closeLayoutEdition(),
            cancelLabel: _t("Seguir editando"),
            cancel: () => {},
        });
    }

    onBlockDragStart(ev, block) {
        this.state.draggingKey = block.key;
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", block.key);
        const blockEl = ev.target.closest("[data-block-key]");
        if (blockEl) {
            ev.dataTransfer.setDragImage(blockEl, 20, 20);
        }
    }

    /**
     * Calcula dónde caería el bloque arrastrado: el bloque más cercano al
     * cursor (también en los huecos entre bloques) y si va delante o detrás.
     * Con bloques que ocupan casi toda la fila se decide por la mitad
     * vertical; con bloques más estrechos, por la mitad horizontal.
     */
    _computeDrop(ev) {
        const container = ev.currentTarget;
        const containerWidth = container.getBoundingClientRect().width || 1;
        let best = null;
        for (const el of container.querySelectorAll("[data-block-key]")) {
            const key = el.dataset.blockKey;
            if (key === this.state.draggingKey) {
                continue;
            }
            const rect = el.getBoundingClientRect();
            const dx = Math.max(rect.left - ev.clientX, 0, ev.clientX - rect.right);
            const dy = Math.max(rect.top - ev.clientY, 0, ev.clientY - rect.bottom);
            const distance = Math.hypot(dx, dy);
            if (!best || distance < best.distance) {
                best = { key, rect, distance };
            }
        }
        if (!best) {
            return null;
        }
        const vertical = best.rect.width >= containerWidth * 0.7;
        const after = vertical
            ? ev.clientY > best.rect.top + best.rect.height / 2
            : ev.clientX > best.rect.left + best.rect.width / 2;
        return { key: best.key, position: after ? "after" : "before", vertical };
    }

    _autoScroll(ev) {
        const scroller = ev.currentTarget.closest(".overflow-auto");
        if (!scroller) {
            return;
        }
        const rect = scroller.getBoundingClientRect();
        if (ev.clientY < rect.top + 80) {
            scroller.scrollTop -= 20;
        } else if (ev.clientY > rect.bottom - 80) {
            scroller.scrollTop += 20;
        }
    }

    onBlocksDragOver(ev) {
        if (!this.state.draggingKey) {
            return;
        }
        ev.preventDefault();
        ev.dataTransfer.dropEffect = "move";
        this._autoScroll(ev);
        const drop = this._computeDrop(ev);
        this.state.dropTargetKey = drop?.key || null;
        this.state.dropPosition = drop?.position || "before";
        this.state.dropVertical = !!drop?.vertical;
    }

    onBlocksDrop(ev) {
        const draggingKey = this.state.draggingKey;
        const drop = draggingKey && this._computeDrop(ev);
        if (drop) {
            ev.preventDefault();
            const blocks = this.state.draftBlocks.filter((block) => block.key !== draggingKey);
            const moved = this.state.draftBlocks.find((block) => block.key === draggingKey);
            const targetIndex = blocks.findIndex((block) => block.key === drop.key);
            if (moved && targetIndex >= 0) {
                blocks.splice(drop.position === "after" ? targetIndex + 1 : targetIndex, 0, moved);
                const changed = blocks.some((block, i) => block.key !== this.state.draftBlocks[i].key);
                if (changed) {
                    this._flipRects = this._captureBlockRects(ev.currentTarget);
                    this.state.draftBlocks = blocks;
                }
            }
        }
        this.onBlockDragEnd();
    }

    _captureBlockRects(container) {
        const rects = new Map();
        for (const el of container.querySelectorAll("[data-block-key]")) {
            rects.set(el.dataset.blockKey, el.getBoundingClientRect());
        }
        return rects;
    }

    /** Animación FLIP: los bloques se deslizan de su sitio anterior al nuevo. */
    _playFlip() {
        const before = this._flipRects;
        this._flipRects = null;
        if (!before) {
            return;
        }
        for (const el of this.blocksRef.el?.querySelectorAll("[data-block-key]") || []) {
            const old = before.get(el.dataset.blockKey);
            if (!old) {
                continue;
            }
            const now = el.getBoundingClientRect();
            const dx = old.left - now.left;
            const dy = old.top - now.top;
            if (dx || dy) {
                el.animate(
                    [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
                    { duration: 250, easing: "ease-out" }
                );
            }
        }
    }

    onBlockDragEnd() {
        this.state.draggingKey = null;
        this.state.dropTargetKey = null;
    }

    async saveLayoutEdition() {
        if (!this.canEditLayout || !this.state.draftBlocks.length) {
            return;
        }
        this.state.layout = await this.orm.call(
            "xtd.dashboard.service",
            "save_dashboard_layout",
            [this.state.draftBlocks]
        );
        this._closeLayoutEdition();
    }

    resizeDashboardBlock(block, direction) {
        const sizes = Object.keys(SIZE_CLASSES);
        const nextIndex = sizes.indexOf(block.size || "medium") + direction;
        if (nextIndex < 0 || nextIndex >= sizes.length) {
            return;
        }
        this.state.draftBlocks = this.state.draftBlocks.map((candidate) => (
            candidate.key === block.key ? { ...candidate, size: sizes[nextIndex] } : candidate
        ));
    }

    toggleBlockHidden(block) {
        this.state.draftBlocks = this.state.draftBlocks.map((candidate) => (
            candidate.key === block.key
                ? { ...candidate, config: { ...candidate.config, hidden: !candidate.config?.hidden } }
                : candidate
        ));
    }
}

registry.category("actions").add("xtendoo_xtd_dashboard.dashboard", XtdDashboard);
