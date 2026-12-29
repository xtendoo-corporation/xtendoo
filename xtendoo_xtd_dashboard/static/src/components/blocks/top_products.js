import { Component, onWillStart, useState } from "@odoo/owl";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { PeriodButtons } from "./period_buttons";
import { formatCurrency } from "./utils";

export class TopProducts extends Component {
    static template = "xtendoo_xtd_dashboard.TopProducts";
    static components = { PeriodButtons };
    static props = { block: Object, data: Object };

    setup() {
        this.orm = useService("orm");
        // Si se cambia de periodo varias veces seguidas solo cuenta la última respuesta.
        this.requests = new KeepLast();
        this.state = useState({ period: "month", products: [] });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const data = await this.requests.add(
                this.orm.call("xtd.dashboard.service", "get_top_products", [this.state.period, 5])
            );
            const maxQty = Math.max(0, ...data.map((item) => item.qty));
            this.state.products = data.map((item) => ({
                id: item.id,
                name: item.name,
                qty: Math.round(item.qty),
                amount: formatCurrency(item.amount, this.props.data.summary.currency),
                barWidth: maxQty > 0 ? (item.qty / maxQty) * 100 : 0,
            }));
        } catch (error) {
            console.warn("No se pudo cargar top productos:", error);
            this.state.products = [];
        }
    }

    onChangePeriod(period) {
        this.state.period = period;
        return this.load();
    }
}
