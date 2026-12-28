import {
  Component,
  onMounted,
  onPatched,
  onWillStart,
  useRef,
  useState,
} from "@odoo/owl";
import {browser} from "@web/core/browser/browser";
import {Dialog} from "@web/core/dialog/dialog";
import {Dropdown} from "@web/core/dropdown/dropdown";
import {DropdownItem} from "@web/core/dropdown/dropdown_item";
import {MultiRecordSelector} from "@web/core/record_selectors/multi_record_selector";
import {deserializeDate, formatDate} from "@web/core/l10n/dates";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";
import {formatFloat} from "@web/core/utils/numbers";
import {getVisibleRows, headerColumnStarts, roundedCellText} from "./report_rows";
import {standardActionServiceProps} from "@web/webclient/actions/action_service";

export class InteractiveMisReportOptions extends Component {
  static template = "xtendoo_mis_report_menu.InteractiveMisReportOptions";
  static components = {Dialog, MultiRecordSelector};
  static props = {
    close: Function,
    options: Object,
    onApply: Function,
  };

  setup() {
    this.state = useState({
      activeTab: "filters",
      target_move: this.props.options.target_move,
      partner_ids: [...(this.props.options.partner_ids || [])],
      analytic_ids: [...(this.props.options.analytic_ids || [])],
      hide_zero: this.props.options.hide_zero,
      landscape_pdf: this.props.options.landscape_pdf,
      rounding: this.props.options.rounding || "none",
      display_columns_description: this.props.options.display_columns_description,
      allow_account_details: this.props.options.allow_account_details,
    });
  }

  setTab(tab) {
    this.state.activeTab = tab;
  }

  updateIds(key, resIds) {
    this.state[key] = resIds;
  }

  updateOption(event) {
    this.state[event.target.name] =
      event.target.type === "checkbox" ? event.target.checked : event.target.value;
  }

  apply() {
    this.props.onApply({...this.state, activeTab: undefined});
    this.props.close();
  }
}

// Opciones que se recuerdan durante la sesión del navegador (por compañías activas).
const SESSION_OPTION_KEYS = [
  "report_id",
  "period_type",
  "date_from",
  "date_to",
  "comparison",
  "comparison_periods",
  "target_move",
  "journal_ids",
  "partner_ids",
  "analytic_ids",
  "hide_zero",
  "landscape_pdf",
  "rounding",
  "display_columns_description",
  "allow_account_details",
];

export class InteractiveMisReport extends Component {
  static template = "xtendoo_mis_report_menu.InteractiveMisReport";
  static components = {Dropdown, DropdownItem};
  static props = {...standardActionServiceProps};

  setup() {
    this.action = useService("action");
    this.notification = useService("notification");
    this.orm = useService("orm");
    this.dialog = useService("dialog");
    this.reportSelect = useRef("reportSelect");
    this.requestSequence = 0;
    this.state = useState({
      unpostedCount: 0,
      loading: true,
      options: {},
      generated: false,
      report: {header: [], body: [], notes: {}},
      expanded: {},
      details: {},
      folded: {},
      search: "",
      sort: null,
    });
    onWillStart(() => this.loadOptions());
    onMounted(() => {
      this.syncReportSelection();
      // Recupera el informe que había abierto en esta sesión del navegador.
      if (this.state.options.report_id) {
        this.loadReport();
      }
    });
    onPatched(() => this.syncReportSelection());
  }

  syncReportSelection() {
    this.reportSelect.el.value = this.state.options.report_id
      ? String(this.state.options.report_id)
      : "";
  }

  get sessionKey() {
    const companies = (user.context?.allowed_company_ids || []).join("-");
    return `xtendoo_mis_report.options:${companies}`;
  }

  readSessionOptions() {
    try {
      return JSON.parse(browser.sessionStorage.getItem(this.sessionKey)) || {};
    } catch {
      return {};
    }
  }

  saveSessionOptions() {
    const saved = {};
    for (const key of SESSION_OPTION_KEYS) {
      saved[key] = this.state.options[key];
    }
    browser.sessionStorage.setItem(this.sessionKey, JSON.stringify(saved));
  }

  clearSessionOptions() {
    browser.sessionStorage.removeItem(this.sessionKey);
  }

  async loadOptions() {
    const stored = this.readSessionOptions();
    try {
      this.state.options = await this.orm.call(
        "mis.report.interactive",
        "get_options",
        [stored]
      );
    } catch (error) {
      if (Object.keys(stored).length) {
        // Opciones guardadas ya no válidas (informe o diario inaccesible, etc.).
        this.clearSessionOptions();
        return this.loadOptions();
      }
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
      if (this.state.options.report_id !== result.options.report_id) {
        this.state.folded = {};
        this.state.sort = null;
      }
      this.state.options = result.options;
      this.state.report = result.report;
      this.state.unpostedCount = result.unposted_count || 0;
      this.state.generated = true;
      this.state.expanded = {};
      this.state.details = {};
      this.saveSessionOptions();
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

  /**
   * Cambia opciones del informe. Con un informe seleccionado se recalcula solo;
   * sin informe, el servidor únicamente normaliza las opciones (fechas, etc.).
   */
  async applyChanges(changes) {
    if (this.state.options.report_id) {
      return this.loadReport(changes);
    }
    const requestSequence = ++this.requestSequence;
    this.state.loading = true;
    try {
      const options = await this.orm.call("mis.report.interactive", "get_options", [
        {...this.state.options, ...changes},
      ]);
      if (requestSequence === this.requestSequence) {
        this.state.options = options;
        this.saveSessionOptions();
      }
    } catch (error) {
      this.notification.add(
        error.data?.message || _t("Could not load report options."),
        {type: "danger"}
      );
    } finally {
      if (requestSequence === this.requestSequence) {
        this.state.loading = false;
      }
    }
  }

  updateOption(event) {
    const name = event.target.name;
    const value =
      event.target.type === "checkbox" ? event.target.checked : event.target.value;
    const changes = {[name]: value};
    if (name === "period_type") {
      // Al cambiar de tipo de periodo se parte de hoy; el servidor calcula las fechas.
      changes.date_from = false;
      changes.date_to = false;
    } else if (name === "date_from" || name === "date_to") {
      if (!value) {
        return;
      }
      changes.period_type = "custom";
      if (name === "date_to" && this.state.options.period_type !== "custom") {
        changes.date_from = this.state.options.date_from;
      }
    }
    return this.applyChanges(changes);
  }

  updateNumberOption(event) {
    const reportId = Number(event.target.value);
    if (reportId) {
      this.state.options = {...this.state.options, report_id: reportId};
      this.loadReport();
    }
  }

  updateOptions(changes) {
    return this.applyChanges(changes);
  }

  shiftPeriod(step) {
    return this.applyChanges({period_shift: step});
  }

  get periodLabel() {
    const {date_from, date_to} = this.state.options;
    if (!date_from || !date_to) {
      return "";
    }
    const from = formatDate(deserializeDate(date_from));
    const to = formatDate(deserializeDate(date_to));
    return from === to ? from : `${from} – ${to}`;
  }

  get journalGroups() {
    // Los diarios se agrupan por compañía (solo se rotulan con varias compañías).
    const groups = new Map();
    for (const journal of this.state.options.journals || []) {
      if (!groups.has(journal.company_id)) {
        groups.set(journal.company_id, {
          id: journal.company_id,
          name: journal.company_name,
          journals: [],
        });
      }
      groups.get(journal.company_id).journals.push(journal);
    }
    return [...groups.values()];
  }

  get journalLabel() {
    const selected = this.state.options.journal_ids || [];
    if (!selected.length) {
      return _t("Todos los diarios");
    }
    if (selected.length === 1) {
      const journal = (this.state.options.journals || []).find(
        (j) => j.id === selected[0]
      );
      return journal ? journal.name : _t("1 diario");
    }
    return _t("%s diarios", selected.length);
  }

  isJournalSelected(journalId) {
    return (this.state.options.journal_ids || []).includes(journalId);
  }

  toggleJournal(journalId) {
    const selected = this.state.options.journal_ids || [];
    return this.applyChanges({
      journal_ids: selected.includes(journalId)
        ? selected.filter((id) => id !== journalId)
        : [...selected, journalId],
    });
  }

  clearJournals() {
    return this.applyChanges({journal_ids: []});
  }

  headerHasContent(header) {
    // MIS Builder envía filas de cabecera vacías: no se pintan.
    return (header.cols || []).some((col) => col.label || col.description);
  }

  toggleHideZero(event) {
    // Se aplica en el navegador: el servidor envía siempre todas las filas.
    this.state.options = {...this.state.options, hide_zero: event.target.checked};
    this.saveSessionOptions();
  }

  get visibleRows() {
    return getVisibleRows(this.state.report.body, {
      hideZero: this.state.options.hide_zero,
      search: this.state.search,
      folded: new Set(Object.keys(this.state.folded).map(Number)),
      sort: this.state.sort,
    });
  }

  get hasFoldableRows() {
    return this.state.report.body.some((row) => row.has_children);
  }

  isFolded(row) {
    return Boolean(this.state.folded[row.index]);
  }

  toggleFold(row) {
    if (this.state.folded[row.index]) {
      delete this.state.folded[row.index];
    } else {
      this.state.folded[row.index] = true;
    }
  }

  foldAll() {
    const folded = {};
    for (const row of this.state.report.body) {
      if (row.has_children) {
        folded[row.index] = true;
      }
    }
    this.state.folded = folded;
  }

  unfoldAll() {
    this.state.folded = {};
  }

  updateSearch(event) {
    this.state.search = event.target.value;
  }

  sortBy(header, columnIndex) {
    const column = headerColumnStarts(header)[columnIndex];
    const current = this.state.sort;
    if (!current || current.column !== column) {
      this.state.sort = {column, direction: "asc"};
    } else if (current.direction === "asc") {
      this.state.sort = {column, direction: "desc"};
    } else {
      this.state.sort = null;
    }
  }

  sortIcon(header, columnIndex) {
    const sort = this.state.sort;
    if (!sort || sort.column !== headerColumnStarts(header)[columnIndex]) {
      return "";
    }
    return sort.direction === "asc" ? "fa fa-sort-asc" : "fa fa-sort-desc";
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

  cellText(cell) {
    return roundedCellText(cell, this.state.options.rounding, (value, digits) =>
      formatFloat(value, {digits: [16, digits]})
    );
  }

  get reportName() {
    const reports = this.state.options.reports || [];
    const report = reports.find((item) => item.id === this.state.options.report_id);
    return report ? report.name : "";
  }

  async openUnposted() {
    const action = await this.orm.call("mis.report.interactive", "action_open_unposted", [
      this.state.options,
    ]);
    return this.action.doAction(action);
  }

  async sendByMail() {
    try {
      const action = await this.orm.call(
        "mis.report.interactive",
        "action_send_by_mail",
        [this.state.options.instance_id]
      );
      this.action.doAction(action);
    } catch (error) {
      this.notification.add(
        error.data?.message || _t("Could not prepare the email."),
        {type: "danger"}
      );
    }
  }

  async executeInstanceAction(method) {
    const action = await this.orm.call("mis.report.instance", method, [
      this.state.options.instance_id,
    ]);
    this.action.doAction(action);
  }
}

registry
  .category("actions")
  .add("xtendoo_mis_report.interactive", InteractiveMisReport);
