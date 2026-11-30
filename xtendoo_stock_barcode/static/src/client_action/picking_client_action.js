/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { QtyWizard } from "../components/qty_wizard/qty_wizard";
import { ProductDetailView } from "../components/product_detail/product_detail";
import { UserBadge, employeeSession, requireEmployee } from "../employee/employee";

export class XtendooStockBarcodePickingClientAction extends Component {
    static template = "xtendoo_stock_barcode.PickingClientAction";
    static components = { ProductDetailView, UserBadge };
    static props = { ...standardActionServiceProps };

    setup() {
        this.actionService = useService("action");
        this.barcodeService = useService("barcode");
        this.notificationService = useService("notification");
        this.orm = useService("orm");
        this.dialogService = useService("dialog");

        // Al volver atrás con el navegador los params de la acción pueden perderse.
        const params = this.props.action.params || {};
        this.pickingId = params.picking_id;
        this.locationId = params.location_id;
        this.mode = params.mode || 'standard';
        this.returnState = params.return_state || null;

        this.employee = useState(employeeSession);
        this.state = useState({
            loading: true,
            updating: false,
            picking: null,
            lastMessage: false,
            lastMessageSuccess: false,
            isWarning: false,
            detailLine: null, // Línea seleccionada para ver el detalle
            lineFilter: "", // Texto del buscador de líneas
        });

        useBus(this.barcodeService.bus, "barcode_scanned", (ev) =>
            this.onBarcodeScanned(ev.detail.barcode)
        );

        onWillStart(async () => {
            await this.loadData();
        });

        this.longPressTimer = null;
        this.isLongPress = false;

        // Cola de operaciones: las pulsaciones rápidas se envían en orden y la pantalla se
        // refresca una sola vez cuando se vacía (antes se recargaba todo en cada pulsación).
        this._queue = Promise.resolve();
        this._pending = 0;
        this._refreshTimer = null;
        onWillUnmount(() => clearTimeout(this._refreshTimer));
    }

    _enqueue(task) {
        this._pending++;
        this._queue = this._queue
            .then(task)
            .catch((error) => console.error("Error en la cola de operaciones:", error))
            .finally(() => {
                this._pending--;
                if (this._pending === 0) {
                    this._scheduleRefresh();
                }
            });
        return this._queue;
    }

    _scheduleRefresh() {
        clearTimeout(this._refreshTimer);
        this._refreshTimer = setTimeout(() => {
            if (this._pending === 0) {
                this.loadData();
            }
        }, 250);
    }

    _normalizeText(value) {
        return String(value ?? "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase();
    }

    /** Cada palabra del buscador debe aparecer en producto, código de barras o albarán. */
    lineMatchesFilter(line) {
        const terms = this._normalizeText(this.state.lineFilter).split(/\s+/).filter(Boolean);
        if (!terms.length) {
            return true;
        }
        const haystack = this._normalizeText(
            [
                line.product_name,
                line.product_barcode,
                line.picking_name,
                ...(line.picking_names || []),
            ].join(" ")
        );
        return terms.every((term) => haystack.includes(term));
    }

    playSound(type) {
        try {
            const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
            const oscillator = audioCtx.createOscillator();
            const gainNode = audioCtx.createGain();
            oscillator.connect(gainNode);
            gainNode.connect(audioCtx.destination);

            if (type === 'error' || type === 'excess') {
                oscillator.type = 'square';
                oscillator.frequency.setValueAtTime(400, audioCtx.currentTime);
                oscillator.frequency.exponentialRampToValueAtTime(100, audioCtx.currentTime + 0.3);
                gainNode.gain.setValueAtTime(0.5, audioCtx.currentTime);
                gainNode.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.3);
                oscillator.start();
                oscillator.stop(audioCtx.currentTime + 0.3);
            } else if (type === 'success') {
                oscillator.type = 'sine';
                oscillator.frequency.setValueAtTime(600, audioCtx.currentTime);
                oscillator.frequency.setValueAtTime(800, audioCtx.currentTime + 0.1);
                gainNode.gain.setValueAtTime(0.3, audioCtx.currentTime);
                gainNode.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.2);
                oscillator.start();
                oscillator.stop(audioCtx.currentTime + 0.2);
            }

            if (navigator.vibrate) {
                if (type === 'error' || type === 'excess') {
                    navigator.vibrate([100, 50, 100]);
                } else {
                    navigator.vibrate(50);
                }
            }
        } catch(e) {}
    }

    async loadData() {
        if (!this.state.picking) {
            this.state.loading = true;
        } else {
            this.state.updating = true;
        }
        try {
            let picking;
            if (this.mode === 'aggregated') {
                picking = await this.orm.call("stock.picking", "action_xt_get_aggregated_barcode_data", [this.locationId]);
            } else {
                picking = await this.orm.call("stock.picking", "action_xt_get_barcode_data", [this.pickingId]);
            }

            // Conservar el valor del input de cantidad para que no se resetee en cada recarga
            const inputQtys = {};
            if (this.state.picking && this.state.picking.lines) {
                this.state.picking.lines.forEach(l => {
                    inputQtys[l.id] = l.input_qty;
                });
            }

            picking.lines.forEach(line => {
                line.input_qty = inputQtys[line.id] || 1;
            });

            this.state.picking = picking;
        } catch (error) {
            this.notificationService.add(_t("Error al cargar datos."), { type: "danger" });
            if (!this.state.picking) {
                // Sin datos que mostrar (p. ej. al volver atrás con el navegador): al menú principal.
                this.actionService.doAction("xtendoo_stock_barcode.action_xtendoo_stock_barcode_main_menu", {
                    clear_breadcrumbs: true,
                });
            }
        } finally {
            this.state.loading = false;
            this.state.updating = false;
        }
    }

    async onBarcodeScanned(barcode) {
        if (!this.state.picking || this.state.picking.state === 'done') return;
        // Las lecturas se procesan en orden, sin pisarse entre ellas.
        return this._enqueue(() => this._processBarcode(barcode));
    }

    async _processBarcode(barcode) {
        try {
            let result;
            if (this.mode === 'aggregated') {
                result = await this.orm.call("stock.picking", "action_xt_process_aggregated_barcode_scan", [this.locationId, barcode]);
            } else {
                result = await this.orm.call("stock.picking", "action_xt_process_barcode_scan", [this.pickingId, barcode]);
            }

            if (result.success) {
                this.state.lastMessage = result.message;
                this.state.lastMessageSuccess = true;
                this.state.isWarning = result.excess || false;
                if (result.excess) {
                    this.playSound('excess');
                } else {
                    this.playSound('success');
                }
                this._scheduleRefresh(); // una sola recarga al terminar la ráfaga de lecturas
            } else if (result.type === 'excess_confirmation') {
                this.playSound('excess');
                this.dialogService.add(ConfirmationDialog, {
                    body: result.message,
                    confirm: async () => {
                        let forceResult;
                        if (this.mode === 'aggregated') {
                            forceResult = await this.orm.call("stock.picking", "action_xt_process_aggregated_barcode_scan", [this.locationId, barcode, true]);
                        } else {
                            forceResult = await this.orm.call("stock.picking", "action_xt_process_barcode_scan", [this.pickingId, barcode, true]);
                        }
                        if (forceResult && forceResult.success) {
                            // Sincronización inmediata tras confirmación
                            this.state.lastMessage = forceResult.message || "";
                            this.state.lastMessageSuccess = true;
                            this.state.isWarning = true;
                            this.playSound('success');
                            await this.loadData();
                        }
                    },
                    cancel: () => {},
                });
            } else {
                this.state.lastMessage = result.error || _t("Error al escanear.");
                this.state.lastMessageSuccess = false;
                this.state.isWarning = false;
                this.playSound('error');
            }
        } catch (error) {
            this.state.lastMessage = error.message?.data?.message || error.message || _t("Error inesperado al escanear.");
            this.state.lastMessageSuccess = false;
            this.playSound('error');
        }
    }

    async completeLine(line) {
        if (!this.state.picking || this.state.picking.state === 'done') return;

        // Actualización optimista
        const originalQty = line.qty_done;
        line.qty_done = line.qty_demand;

        return this._enqueue(async () => {
            try {
                let result;
                if (this.mode === 'aggregated') {
                    result = await this.orm.call("stock.picking", "action_xt_complete_aggregated_line", [line.move_ids]);
                } else {
                    result = await this.orm.call("stock.picking", "action_xt_complete_line", [this.pickingId, line.id]);
                }
                if (result.success) {
                    this.state.lastMessage = _t("Línea completada correctamente.");
                    this.state.lastMessageSuccess = true;
                    this.playSound('success');
                } else {
                    line.qty_done = originalQty;
                    this.state.lastMessage = result.error || _t("Error al completar la línea.");
                    this.state.lastMessageSuccess = false;
                    this.playSound('error');
                }
            } catch (error) {
                line.qty_done = originalQty;
                this.state.lastMessage = error.message?.data?.message || error.message || _t("Error inesperado al completar la línea.");
                this.state.lastMessageSuccess = false;
                this.playSound('error');
            }
        });
    }

    async resetLine(line) {
        if (!this.state.picking || this.state.picking.state === 'done') return;

        // Actualización optimista
        const originalQty = line.qty_done;
        line.qty_done = 0;

        return this._enqueue(async () => {
            try {
                if (this.mode === 'aggregated') {
                    await this.orm.call("stock.picking", "action_xt_reset_aggregated_line", [line.move_ids]);
                } else {
                    await this.orm.call("stock.picking", "action_xt_reset_line", [this.pickingId, line.id]);
                }
            } catch (error) {
                line.qty_done = originalQty;
            }
        });
    }

    async adjustQty(line, qty) {
        if (!this.state.picking || this.state.picking.state === 'done') return;

        const val = parseFloat(qty);
        if (isNaN(val) || val === 0) return;

        // Actualización optimista inmediata: si se supera la demanda, ésta sube (4/4).
        line.qty_done = Math.max(0, line.qty_done + val);
        if (line.qty_done > line.qty_demand) {
            line.qty_demand = line.qty_done;
        }

        return this._enqueue(async () => {
            try {
                let result;
                if (this.mode === 'aggregated') {
                    result = await this.orm.call("stock.picking", "action_xt_add_aggregated_qty", [line.move_ids, val]);
                } else {
                    result = await this.orm.call("stock.picking", "action_xt_adjust_qty", [this.pickingId, line.id, val]);
                }
                if (result && result.success) {
                    this.state.lastMessage = result.message || _t("Cantidad actualizada.");
                    this.state.lastMessageSuccess = true;
                    this.state.isWarning = result.excess || false;
                    this.playSound(result.excess ? 'excess' : 'success');
                } else {
                    if (result && result.error) {
                        this.notificationService.add(result.error, { type: "danger" });
                    }
                    this._scheduleRefresh(); // volver al valor real del servidor
                }
            } catch (error) {
                this.notificationService.add(_t("Error al actualizar la cantidad."), { type: "danger" });
                this._scheduleRefresh();
            }
        });
    }

    /** Albarán de las operaciones validadas (se descarga/abre como PDF). */
    async printReport(pickingIds) {
        if (!pickingIds || !pickingIds.length) {
            return;
        }
        try {
            const action = await this.orm.call("stock.picking", "xt_barcode_report_action", [pickingIds]);
            await this.actionService.doAction(action);
        } catch (error) {
            console.error("Error al generar el albarán:", error);
            this.notificationService.add(_t("No se pudo generar el albarán."), { type: "warning" });
        }
    }

    /** Tras cerrarse el asistente (p. ej. entrega parcial) imprime si la operación quedó hecha. */
    async printIfDone(pickingIds) {
        try {
            const pickings = await this.orm.read("stock.picking", pickingIds, ["state"]);
            await this.printReport(pickings.filter((p) => p.state === "done").map((p) => p.id));
        } catch (error) {
            console.error(error);
        }
    }

    async validatePicking() {
        await this._queue; // que no quede ninguna cantidad por enviar
        // Quien valida debe estar identificado con su PIN: queda anotado en la operación.
        if (!employeeSession.id && !(await requireEmployee(this.dialogService))) {
            return;
        }
        const kwargs = { context: { xt_barcode_employee_id: employeeSession.id } };
        try {
            let result;
            if (this.mode === 'aggregated') {
                result = await this.orm.call("stock.picking", "action_xt_validate_aggregated_pickings", [this.locationId], kwargs);
            } else {
                result = await this.orm.call("stock.picking", "action_xt_barcode_validate", [[this.pickingId]], kwargs);
            }

            const action = result && result.action ? result.action : (result && typeof result === 'object' && result.type ? result : null);
            if (action) {
                if (result.xt_validated_ids && result.xt_validated_ids.length) {
                    await this.printReport(result.xt_validated_ids);
                    return this.actionService.doAction(action);
                }
                // Asistente intermedio (p. ej. entrega parcial): se imprime si al cerrarlo quedó validada.
                const ids = this.mode === 'aggregated' ? [] : [this.pickingId];
                return this.actionService.doAction(action, {
                    onClose: () => ids.length && this.printIfDone(ids),
                });
            }

            // Si llegamos aquí sin redirección, es que se ha validado (éxito manual o sin wizard)
            this.state.lastMessage = _t("Operación validada correctamente. Pulsa salir.");
            this.state.lastMessageSuccess = true;
            this.playSound('success');

            if (result && result.success) {
                this.notificationService.add(result.message || _t("Operación validada correctamente."), { type: "success" });
                if (result.xt_validated_ids && result.xt_validated_ids.length) {
                    await this.printReport(result.xt_validated_ids);
                }
                if (result.finished) {
                    // Esperar un poco para que el usuario vea el mensaje antes de salir si es automático
                    setTimeout(() => this.exitAction(), 2000);
                } else {
                    await this.loadData();
                }
            } else if (result && result.error) {
                this.notificationService.add(result.error, { type: "danger" });
                this.state.lastMessage = result.error;
                this.state.lastMessageSuccess = false;
                this.playSound('error');
            } else {
                // Caso por defecto: se ha validado pero no hay respuesta estructurada (ej. button_validate directo)
                await this.printReport(this.mode === 'aggregated' ? [] : [this.pickingId]);
                await this.loadData();
            }
        } catch (error) {
            const msg = error.message?.data?.message || error.message || _t("Error al validar el picking.");
            this.notificationService.add(msg, { type: "danger" });
            this.state.lastMessage = msg;
            this.state.lastMessageSuccess = false;
            this.playSound('error');
        }
    }

    exitAction() {
        if (this.state.detailLine) {
            this.state.detailLine = null;
            return;
        }

        if (this.returnState) {
            return this.actionService.doAction({
                type: "ir.actions.client",
                tag: "xtendoo_stock_barcode_picking_list",
                name: _t("Entradas"),
                params: {
                    domain: [["picking_type_code", "=", "incoming"], ["picking_type_id.warehouse_id.tp_is_central_request_hub", "=", true]],
                    state: this.returnState
                }
            }, { clear_breadcrumbs: true });
        }

        try {
            // Intentar volver atrás en el stack de acciones (breadcrumb anterior)
            return this.actionService.restore();
        } catch (e) {
            // Fallback por si restore falla
            if (this.mode === 'aggregated') {
                this.actionService.doAction("xtendoo_stock_barcode.action_xtendoo_stock_barcode_main_menu", { clear_breadcrumbs: true });
            } else {
                this.actionService.doAction("xtendoo_stock_barcode.action_xtendoo_stock_barcode_main_menu", { clear_breadcrumbs: true });
            }
        }
    }

    async handleBtnClick(line, val) {
        if (this.isLongPress) return;
        await this.adjustQty(line, val * (line.input_qty || 1));
    }

    onLineStart(line) {
        if (this.longPressTimer) clearTimeout(this.longPressTimer);
        this.isLongPress = false;
        this.longPressTimer = setTimeout(() => {
            this.isLongPress = true;
            this.state.detailLine = line;
        }, 600);
    }

    onLineEnd() {
        clearTimeout(this.longPressTimer);
    }


    async onDetailConfirm(val) {
        if (!this.state.detailLine) return;

        const currentQty = this.state.detailLine.qty_done;
        const diff = val - currentQty;

        if (diff !== 0) {
            await this.adjustQty(this.state.detailLine, diff);
        }
        this.state.detailLine = null;
    }
}

registry.category("actions").add("xtendoo_stock_barcode_client_action", XtendooStockBarcodePickingClientAction);
