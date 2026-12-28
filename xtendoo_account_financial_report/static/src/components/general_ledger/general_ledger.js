import {Component, onWillStart, useState} from "@odoo/owl";
import {Dialog} from "@web/core/dialog/dialog";
import {MultiRecordSelector} from "@web/core/record_selectors/multi_record_selector";
import {browser} from "@web/core/browser/browser";
import {Dropdown} from "@web/core/dropdown/dropdown";
import {DropdownItem} from "@web/core/dropdown/dropdown_item";
import {deserializeDate, formatDate} from "@web/core/l10n/dates";
import {formatFloat} from "@web/core/utils/numbers";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {standardActionServiceProps} from "@web/webclient/actions/action_service";

const MODEL = "xtd.general.ledger";
// Importes en miles / millones: solo cambia lo que se muestra.
const ROUNDING = {
  thousands: {divider: 1000, digits: 0},
  millions: {divider: 1000000, digits: 2},
};
const SESSION_KEY = "xtendoo_general_ledger.options";
const SESSION_OPTION_KEYS = [
  "period_type",
  "period_shift",
  "date_from",
  "date_to",
  "target_move",
  "comparison",
  "comparison_periods",
  "journal_ids",
  "partner_ids",
  "analytic_ids",
  "hide_zero",
  "rounding",
];
// "Expand all" would fire one request per account: keep it reasonable.
const EXPAND_ALL_LIMIT = 30;

export class XtdGeneralLedgerFilters extends Component {
  static template = "xtendoo_account_financial_report.GeneralLedgerFilters";
  static components = {Dialog, MultiRecordSelector};
  static props = {
    close: Function,
    options: Object,
    onApply: Function,
  };

  setup() {
    this.state = useState({
      partner_ids: [...(this.props.options.partner_ids || [])],
      analytic_ids: [...(this.props.options.analytic_ids || [])],
    });
  }

  update(key, resIds) {
    this.state[key] = resIds;
  }

  clear() {
    this.state.partner_ids = [];
    this.state.analytic_ids = [];
  }

  apply() {
    this.props.onApply({
      partner_ids: this.state.partner_ids,
      analytic_ids: this.state.analytic_ids,
    });
    this.props.close();
  }
}

export class XtdGeneralLedger extends Component {
  static template = "xtendoo_account_financial_report.GeneralLedger";
  static components = {Dropdown, DropdownItem};
  static props = {...standardActionServiceProps};

  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.dialog = useService("dialog");
    this.state = useState({
      loading: true,
      options: {},
      accounts: [],
      totals: {},
      unpostedCount: 0,
      // account id -> {lines, hasMore, offset, loading}
      open: {},
      search: "",
    });
    this._searchTimer = null;
    onWillStart(() => this.load(this.restoreOptions()));
  }

  // ------------------------------------------------------------------
  // Loading
  // ------------------------------------------------------------------
  get storageKey() {
    return `${SESSION_KEY}:${(this.env.services.company?.activeCompanyIds || []).join("-")}`;
  }

  restoreOptions() {
    try {
      return JSON.parse(browser.sessionStorage.getItem(this.storageKey) || "{}");
    } catch {
      return {};
    }
  }

  storeOptions() {
    const stored = {};
    for (const key of SESSION_OPTION_KEYS) {
      stored[key] = this.state.options[key];
    }
    browser.sessionStorage.setItem(this.storageKey, JSON.stringify(stored));
  }

  async load(changes = {}) {
    this.state.loading = true;
    try {
      const options = {...this.state.options, ...changes, search: this.state.search};
      const data = await this.orm.call(MODEL, "get_accounts", [options]);
      this.state.options = data.options;
      this.state.accounts = data.accounts;
      this.state.totals = data.totals;
      this.state.unpostedCount = data.unposted_count || 0;
      this.state.open = {};
      this.storeOptions();
    } finally {
      this.state.loading = false;
    }
  }

  // ------------------------------------------------------------------
  // Filters
  // ------------------------------------------------------------------
  onPeriodTypeChange(ev) {
    this.load({period_type: ev.target.value, period_shift: 0, date_from: false, date_to: false});
  }

  shiftPeriod(step) {
    const {period_type: type, period_shift: shift} = this.state.options;
    if (type === "custom") {
      return;
    }
    this.load({period_shift: (shift || 0) + step});
  }

  onDateChange(ev) {
    if (ev.target.value) {
      this.load({period_type: "custom", [ev.target.name]: ev.target.value});
    }
  }

  onTargetMoveChange(ev) {
    this.load({target_move: ev.target.value});
  }

  onComparisonChange(ev) {
    this.load({comparison: ev.target.value});
  }

  onComparisonPeriodsChange(ev) {
    const count = parseInt(ev.target.value, 10);
    if (count >= 1) {
      this.load({comparison_periods: Math.min(count, 3)});
    }
  }

  get comparisonRanges() {
    return this.state.options.comparison_ranges || [];
  }

  get comparisonCount() {
    return this.comparisonRanges.length;
  }

  rangeLabel(range) {
    return `${this.formatDate(range.date_from)} – ${this.formatDate(range.date_to)}`;
  }

  onRoundingChange(ev) {
    this.load({rounding: ev.target.value});
  }

  toggleHideZero() {
    this.load({hide_zero: !this.state.options.hide_zero});
  }

  onSearchInput(ev) {
    this.state.search = ev.target.value;
    browser.clearTimeout(this._searchTimer);
    this._searchTimer = browser.setTimeout(() => this.load(), 300);
  }

  get journalGroups() {
    const groups = {};
    for (const journal of this.state.options.journals || []) {
      (groups[journal.company_name] ||= []).push(journal);
    }
    return Object.entries(groups).map(([company, journals]) => ({company, journals}));
  }

  get journalLabel() {
    const selected = this.state.options.journal_ids || [];
    if (!selected.length) {
      return "Todos los diarios";
    }
    if (selected.length === 1) {
      const journal = this.state.options.journals.find((j) => j.id === selected[0]);
      return journal ? journal.name : "1 diario";
    }
    return `${selected.length} diarios`;
  }

  isJournalSelected(id) {
    return (this.state.options.journal_ids || []).includes(id);
  }

  toggleJournal(id) {
    const selected = new Set(this.state.options.journal_ids || []);
    if (!selected.delete(id)) {
      selected.add(id);
    }
    this.load({journal_ids: [...selected]});
  }

  get extraFilterCount() {
    const options = this.state.options;
    return (options.partner_ids || []).length + (options.analytic_ids || []).length;
  }

  openFilters() {
    this.dialog.add(XtdGeneralLedgerFilters, {
      options: this.state.options,
      onApply: (changes) => this.load(changes),
    });
  }

  clearJournals() {
    this.load({journal_ids: []});
  }

  get periodLabel() {
    const {date_from: from, date_to: to} = this.state.options;
    if (!from || !to) {
      return "";
    }
    return `${this.formatDate(from)} – ${this.formatDate(to)}`;
  }

  // ------------------------------------------------------------------
  // Accounts and lines
  // ------------------------------------------------------------------
  isOpen(accountId) {
    return accountId in this.state.open;
  }

  async toggleAccount(account) {
    if (this.isOpen(account.id)) {
      delete this.state.open[account.id];
      return;
    }
    this.state.open[account.id] = {lines: [], hasMore: false, offset: 0, loading: true};
    await this.fetchLines(account.id);
  }

  async fetchLines(accountId) {
    const entry = this.state.open[accountId];
    if (!entry) {
      return;
    }
    entry.loading = true;
    const data = await this.orm.call(MODEL, "get_lines", [
      this.state.options,
      accountId,
      entry.offset,
    ]);
    if (this.state.open[accountId] !== entry) {
      return;
    }
    entry.lines.push(...data.lines);
    entry.offset = data.offset;
    entry.hasMore = data.has_more;
    entry.loading = false;
  }

  loadMore(account) {
    return this.fetchLines(account.id);
  }

  async expandAll() {
    const candidates = this.state.accounts.filter(
      (account) => !this.isOpen(account.id)
    );
    const batch = candidates.slice(0, EXPAND_ALL_LIMIT);
    if (candidates.length > batch.length) {
      this.notification.add(
        `Se despliegan las primeras ${EXPAND_ALL_LIMIT} cuentas; filtra para ver el resto.`,
        {type: "info"}
      );
    }
    for (const account of batch) {
      this.state.open[account.id] = {lines: [], hasMore: false, offset: 0, loading: true};
    }
    await Promise.all(batch.map((account) => this.fetchLines(account.id)));
  }

  collapseAll() {
    this.state.open = {};
  }

  async openUnposted() {
    const action = await this.orm.call(MODEL, "action_open_unposted", [this.state.options]);
    return this.action.doAction(action);
  }

  async openMoveLines(account) {
    const action = await this.orm.call(MODEL, "action_open_move_lines", [
      this.state.options,
      account.id,
    ]);
    return this.action.doAction(action);
  }

  openMove(line) {
    return this.action.doAction({
      type: "ir.actions.act_window",
      res_model: "account.move",
      res_id: line.move_id,
      views: [[false, "form"]],
      target: "current",
    });
  }

  // ------------------------------------------------------------------
  // Export
  // ------------------------------------------------------------------
  async exportReport(type) {
    const action = await this.orm.call(MODEL, "action_export", [this.state.options, type]);
    return this.action.doAction(action);
  }

  // ------------------------------------------------------------------
  // Formatting
  // ------------------------------------------------------------------
  formatDate(value) {
    return value ? formatDate(deserializeDate(value)) : "";
  }

  formatAmount(value) {
    const rounding = this.state.options.rounding;
    const spec = ROUNDING[rounding];
    const text = spec
      ? formatFloat(value / spec.divider, {digits: [16, spec.digits]})
      : formatFloat(value, {digits: [16, 2]});
    const symbol = this.state.options.currency_symbol;
    return symbol ? `${text}\u00a0${symbol}` : text;
  }

  amountClass(value) {
    if (!value) {
      return "o_xt_gl_zero";
    }
    return value < 0 ? "o_xt_gl_negative" : "";
  }
}

registry.category("actions").add("xtendoo_general_ledger", XtdGeneralLedger);
