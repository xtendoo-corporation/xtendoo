import {
  Component,
  onMounted,
  onPatched,
  onWillStart,
  useRef,
  useState,
} from "@odoo/owl";
import {Dialog} from "@web/core/dialog/dialog";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {standardActionServiceProps} from "@web/webclient/actions/action_service";

export class InteractiveMisReportOptions extends Component {
  static template = "xtendoo_mis_report_menu.InteractiveMisReportOptions";
  static components = {Dialog};
  static props = {
    close: Function,
    options: Object,
    onApply: Function,
  };

  setup() {
    this.state = useState({
      activeTab: "filters",
      target_move: this.props.options.target_move,
      journal_ids: [...(this.props.options.journal_ids || [])],
      hide_zero: this.props.options.hide_zero,
      landscape_pdf: this.props.options.landscape_pdf,
      display_columns_description: this.props.options.display_columns_description,
      wide_display_by_default: this.props.options.wide_display_by_default,
      allow_account_details: this.props.options.allow_account_details,
    });
  }

  setTab(tab) {
    this.state.activeTab = tab;
  }

  updateOption(event) {
    this.state[event.target.name] =
      event.target.type === "checkbox" ? event.target.checked : event.target.value;
  }

  toggleJournal(journalId) {
    this.state.journal_ids = this.state.journal_ids.includes(journalId)
      ? this.state.journal_ids.filter((id) => id !== journalId)
      : [...this.state.journal_ids, journalId];
  }

  clearJournals() {
    this.state.journal_ids = [];
  }

  apply() {
    this.props.onApply({...this.state, activeTab: undefined});
    this.props.close();
  }
}

export class InteractiveMisReport extends Component {
  static template = "xtendoo_mis_report_menu.InteractiveMisReport";
  static props = {...standardActionServiceProps};

  setup() {
    this.action = useService("action");
    this.notification = useService("notification");
    this.orm = useService("orm");
    this.dialog = useService("dialog");
    this.reportSelect = useRef("reportSelect");
    this.requestSequence = 0;
    this.state = useState({
      loading: true,
      options: {},
      generated: false,
      report: {header: [], body: [], notes: {}},
      expanded: {},
      details: {},
    });
    onWillStart(() => this.loadOptions());
    onMounted(() => this.syncReportSelection());
    onPatched(() => this.syncReportSelection());
  }

  syncReportSelection() {
    this.reportSelect.el.value = this.state.options.report_id
      ? String(this.state.options.report_id)
      : "";
  }

  async loadOptions() {
    try {
      this.state.options = await this.orm.call(
        "mis.report.interactive",
        "get_options",
        [{}]
      );
    } catch (error) {
      this.notification.add(
        error.data?.message || _t("Could not load report options."),
        {
          type: "danger",
        }
      );
    } finally {
      this.state.loading = false;
    }
  }

  async loadReport(changes = {}) {
    const requestSequence = ++this.requestSequence;
    this.state.loading = true;
    try {
      const result = await this.orm.call("mis.report.interactive", "get_report_data", [
        {...this.state.options, ...changes},
      ]);
      if (requestSequence !== this.requestSequence) {
        return;
      }
      this.state.options = result.options;
      this.state.report = result.report;
      this.state.generated = true;
      this.state.expanded = {};
      this.state.details = {};
    } catch (error) {
      this.notification.add(error.data?.message || _t("Could not load the report."), {
        type: "danger",
      });
    } finally {
      if (requestSequence === this.requestSequence) {
        this.state.loading = false;
      }
    }
  }

  updateOption(event) {
    const value =
      event.target.type === "checkbox" ? event.target.checked : event.target.value;
    this.updateOptions({[event.target.name]: value});
  }

  updateNumberOption(event) {
    const reportId = Number(event.target.value);
    if (reportId) {
      this.state.options = {...this.state.options, report_id: reportId};
      this.loadReport();
    }
  }

  updateOptions(changes) {
    this.state.options = {...this.state.options, ...changes, report_id: false};
    this.state.generated = false;
    this.state.report = {header: [], body: [], notes: {}};
    this.state.expanded = {};
    this.state.details = {};
  }

  openOptions() {
    this.dialog.add(InteractiveMisReportOptions, {
      options: this.state.options,
      onApply: (options) => this.updateOptions(options),
    });
  }

  async drilldown(cell) {
    if (!cell.drilldown_arg) {
      return;
    }
    const action = await this.orm.call("mis.report.instance", "drilldown", [
      this.state.options.instance_id,
      cell.drilldown_arg,
    ]);
    this.action.doAction(action);
  }

  async toggleDetails(row) {
    if (this.state.expanded[row.id]) {
      this.state.expanded[row.id] = false;
      return;
    }
    if (!this.state.details[row.id]) {
      this.state.details[row.id] = await this.orm.call(
        "mis.report.interactive",
        "get_account_details",
        [this.state.options.instance_id, row.kpi_id]
      );
    }
    this.state.expanded[row.id] = true;
  }

  async executeInstanceAction(method) {
    const action = await this.orm.call("mis.report.instance", method, [
      this.state.options.instance_id,
    ]);
    this.action.doAction(action);
  }

  async saveReport() {
    const report = this.state.options.reports.find(
      (item) => item.id === this.state.options.report_id
    );
    const action = await this.orm.call("mis.report.interactive", "save_report", [
      this.state.options.instance_id,
      `${report.name} ${this.state.options.date_to}`,
    ]);
    this.action.doAction(action);
  }
}

registry
  .category("actions")
  .add("xtendoo_mis_report.interactive", InteractiveMisReport);
