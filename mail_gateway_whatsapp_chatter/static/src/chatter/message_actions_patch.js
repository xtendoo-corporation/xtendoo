/** @odoo-module **/

// Importar mail_gateway garantiza que sus acciones ya están registradas.
import "@mail_gateway/core/common/message_actions.esm";
import {messageActionsRegistry} from "@mail/core/common/message_actions";

// En Odoo 19, MessageReactions pide las acciones del mensaje sin pasar `thread`
// y las condiciones de mail_gateway leen `thread.model` sin comprobarlo, lo que
// rompe el chatter en cuanto hay un mensaje con reacciones.
// Sin hilo, estas acciones no aplican.
for (const id of ["link_gateway_to_thread", "send_with_gateway"]) {
    const action = messageActionsRegistry.get(id, null);
    if (!action || typeof action.condition !== "function") {
        continue;
    }
    const originalCondition = action.condition;
    action.condition = function (params) {
        return Boolean(params?.thread) && originalCondition.call(this, params);
    };
}
