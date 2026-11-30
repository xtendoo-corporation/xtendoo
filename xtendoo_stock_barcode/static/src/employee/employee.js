/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { Component, onMounted, reactive, useRef, useState } from "@odoo/owl";

/**
 * Empleado identificado con su PIN en la PDA. Se comparte entre el menú, los listados y
 * la pantalla de operación; se pierde al recargar la página.
 */
export const employeeSession = reactive({ id: false, name: "" });

export class EmployeePinDialog extends Component {
    static template = "xtendoo_stock_barcode.EmployeePinDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        onValidated: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.pinInput = useRef("pinInput");
        this.state = useState({ pin: "", error: "", busy: false });
        onMounted(() => this.pinInput.el && this.pinInput.el.focus());
    }

    async confirm() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            const employee = await this.orm.call("hr.employee", "xt_barcode_check_pin", [this.state.pin]);
            employeeSession.id = employee.id;
            employeeSession.name = employee.name;
            this.props.onValidated && this.props.onValidated(employee);
            this.props.close();
        } catch (error) {
            this.state.error =
                error.data?.message || error.message || _t("No se pudo comprobar el PIN.");
            this.state.pin = "";
            if (this.pinInput.el) {
                this.pinInput.el.focus();
            }
        } finally {
            this.state.busy = false;
        }
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.confirm();
        }
    }
}

/** Pide el PIN y devuelve una promesa: true si el empleado quedó identificado. */
export function requireEmployee(dialogService) {
    return new Promise((resolve) => {
        let validated = false;
        dialogService.add(
            EmployeePinDialog,
            { onValidated: () => (validated = true) },
            { onClose: () => resolve(validated) }
        );
    });
}

/**
 * Usuario de Odoo actual, en la esquina superior derecha. «Cambiar usuario» cierra la
 * sesión y vuelve a esta pantalla tras acceder con otro usuario (se piden sus credenciales).
 */
export class UserBadge extends Component {
    static template = "xtendoo_stock_barcode.UserBadge";
    static props = {};

    setup() {
        this.dialogService = useService("dialog");
        this.userName = user.name;
    }

    changeUser() {
        this.dialogService.add(ConfirmationDialog, {
            title: _t("Cambiar usuario"),
            body: _t(
                "Se cerrará la sesión de %s y tendrás que acceder con otro usuario.",
                this.userName
            ),
            confirmLabel: _t("Cambiar usuario"),
            confirm: () => {
                const back = "/odoo/action-xtendoo_stock_barcode.action_xtendoo_stock_barcode_main_menu";
                window.location.href = `/web/session/logout?redirect=${encodeURIComponent(back)}`;
            },
            cancel: () => {},
        });
    }
}
