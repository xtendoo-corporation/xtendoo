import { Component, onWillStart, useState } from "@odoo/owl";
import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

const { DateTime } = luxon;

export class Activities extends Component {
    static template = "xtendoo_xtd_dashboard.Activities";
    static props = { block: Object, data: Object };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ activities: [] });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const today = DateTime.local().startOf("day");
            // Sin filtro de fecha: las vencidas son las que más importan, y se
            // ordena por vencimiento para que salgan primero.
            const records = await this.orm.searchRead(
                "mail.activity",
                [["user_id", "=", user.userId]],
                ["res_name", "summary", "date_deadline"],
                { limit: 5, order: "date_deadline asc, id asc" }
            );
            this.state.activities = records.map((record) => {
                const deadline = deserializeDate(record.date_deadline);
                const due = deadline < today ? "overdue" : deadline.hasSame(today, "day") ? "today" : "planned";
                return { ...record, due, date: formatDate(deadline) };
            });
        } catch (error) {
            console.warn("No se pudieron cargar las actividades:", error);
            this.state.activities = [];
        }
    }

    openAll() {
        this.action.doAction("mail.mail_activity_action");
    }
}
