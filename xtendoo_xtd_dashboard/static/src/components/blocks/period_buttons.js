import { Component } from "@odoo/owl";

export class PeriodButtons extends Component {
    static template = "xtendoo_xtd_dashboard.PeriodButtons";
    static props = { value: String, onChange: Function };
}
