import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";

patch(PosStore.prototype, {
    // @Override
    getDefaultPartnerId() {
        return this.config._default_partner_id || super.getDefaultPartnerId();
    },

    _getXtendooDefaultPartner() {
        const id = this.config._default_partner_id;
        return id ? this.models["res.partner"].get(id) : null;
    },

    // @Override
    createNewOrder(data = {}) {
        const order = super.createNewOrder(...arguments);
        const partner = this._getXtendooDefaultPartner();
        if (partner && !order.partner_id) {
            order.setPartner(partner);
        }
        return order;
    },

    // @Override
    getEmptyOrder() {
        const order = super.getEmptyOrder(...arguments);
        // Pedidos vacíos ya existentes (restaurados/creados antes de configurar el cliente)
        const partner = this._getXtendooDefaultPartner();
        if (partner && order && !order.partner_id && order.isEmpty()) {
            order.setPartner(partner);
        }
        return order;
    },

    // @Override
    async afterProcessServerData() {
        await super.afterProcessServerData(...arguments);
        // Pedidos abiertos vacíos y sin cliente (restaurados al abrir la caja)
        const partner = this._getXtendooDefaultPartner();
        if (partner) {
            for (const order of this.models["pos.order"].getAll()) {
                if (!order.finalized && !order.isSynced && order.isEmpty() && !order.partner_id) {
                    order.setPartner(partner);
                }
            }
        }
    },
});
