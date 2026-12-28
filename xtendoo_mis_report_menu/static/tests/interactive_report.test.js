import {expect, test} from "@odoo/hoot";
import {WebClient} from "@web/webclient/webclient";
import {
  contains,
  defineActions,
  getService,
  mockService,
  mountWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

import "@xtendoo_mis_report_menu/components/interactive_report/interactive_report";
import {roundedCellText} from "@xtendoo_mis_report_menu/components/interactive_report/report_rows";

defineMailModels();

defineActions([
  {
    id: 1,
    name: "Interactive MIS Report",
    tag: "xtendoo_mis_report.interactive",
    type: "ir.actions.client",
  },
]);

test("loads and renders an interactive MIS report", async () => {
  const options = {
    company_ids: [1],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [{id: 3, name: "Bank", company_id: 1, company_name: "My Company"}],
    landscape_pdf: false,
    wide_display_by_default: false,
    period_type: "year",
    report_id: false,
    reports: [{id: 7, name: "Balance Abreviado"}],
    target_move: "posted",
  };
  mockService("orm", {
    call(model, method) {
      expect.step(`${model}.${method}`);
      if (method === "get_options") {
        return options;
      }
      return {
        options: {...options, report_id: 7, instance_id: 42},
        report: {
          body: [
            {
              cells: [{cell_id: "10##20#", val_r: "1.000,00"}],
              id: "kpi_10",
              label: "Activo",
            },
          ],
          header: [
            {cols: [{colspan: 1, label: "2026"}]},
            {cols: [{colspan: 1, label: ""}]},
          ],
          notes: {},
        },
      };
    },
  });

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);

  expect.verifySteps(["mis.report.interactive.get_options"]);
  expect(".o_xt_mis_report").toHaveCount(1);
  expect(".o_control_panel .flex-wrap").toHaveCount(1);
  expect(".o_control_panel .form-select-sm").toHaveCount(3);
  expect("select[name='report_id']").toHaveValue("");
  expect("select[name='report_id'] option:checked").toHaveText("Seleccione un informe");
  expect(".o_control_panel button:contains('Opciones')").toHaveCount(1);
  expect(".o_xt_period_label").toHaveText(/2026/);
  expect(".o_control_panel input[type='date']").toHaveCount(0);
  expect(".o_control_panel").not.toHaveText(/Generar informe/);
  expect(".o_control_panel").not.toHaveText(/Publicados|Compañías/);
  expect(".o_xt_mis_report").toHaveText(/seleccione un informe/);
  expect(".o_list_table").toHaveCount(0);
  await contains("select[name='report_id']").select("7");
  expect.verifySteps(["mis.report.interactive.get_report_data"]);
  expect(".o_list_table").toHaveText(/Activo/);
  expect(".o_list_table").toHaveText(/1.000,00/);
  await contains("button", {text: "Opciones"}).click();
  expect(".modal-title").toHaveText("Opciones del informe");
  expect(".modal-body").toHaveText(/Solo asientos publicados/);
  expect(".modal-body").not.toHaveText(/Diarios/);
  expect(".modal-body").toHaveText(/Contactos/);
  expect(".modal-body .o_multi_record_selector").toHaveCount(2);
  expect(".modal-body").toHaveText(/Ocultar líneas con importe cero/);
  expect(".modal-body").not.toHaveText(/Filtro analítico/);
  await contains("button", {text: "Presentación"}).click();
  expect(".modal-body").not.toHaveText(/Ocultar líneas con importe cero/);
  await contains("button", {text: "Cancelar"}).click();
  await contains("select[name='period_type']").select("month");
  // Con un informe abierto, cambiar el periodo lo recalcula sin perder la selección.
  expect.verifySteps(["mis.report.interactive.get_report_data"]);
  expect("select[name='report_id']").toHaveValue("7");
  expect(".o_list_table").toHaveText(/Activo/);
  await contains(".o_xt_period_next").click();
  expect.verifySteps(["mis.report.interactive.get_report_data"]);
  await contains(".o_xt_period_prev").click();
  expect.verifySteps(["mis.report.interactive.get_report_data"]);
  expect("select[name='report_id']").toHaveValue("7");
});

test("period arrows work without a report and options persist in session", async () => {
  const options = {
    company_ids: [1],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [],
    landscape_pdf: false,
    wide_display_by_default: false,
    period_type: "year",
    report_id: false,
    reports: [{id: 7, name: "Balance Abreviado"}],
    target_move: "posted",
  };
  const calls = [];
  mockService("orm", {
    call(model, method, args) {
      calls.push([method, args[0]]);
      if (method === "get_options") {
        return args[0].period_shift
          ? {...options, date_from: "2027-01-01", date_to: "2027-12-31"}
          : {...options, ...args[0]};
      }
      return {
        options: {...options, ...args[0], report_id: 7, instance_id: 42},
        report: {body: [], header: [], notes: {}},
      };
    },
  });

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);
  await contains(".o_xt_period_next").click();
  expect(calls.at(-1)).toEqual(["get_options", {...options, period_shift: 1}]);
  expect(".o_xt_period_label").toHaveText(/2027/);
  expect(".o_list_table").toHaveCount(0);
  await contains("select[name='report_id']").select("7");
  expect(calls.at(-1)[0]).toBe("get_report_data");

  // Al volver a abrir la pantalla en la misma sesión se restaura y se recalcula.
  calls.length = 0;
  await getService("action").doAction(1);
  expect(calls[0][0]).toBe("get_options");
  expect(calls[0][1].report_id).toBe(7);
  expect(calls[0][1].date_from).toBe("2027-01-01");
  expect(calls.at(-1)[0]).toBe("get_report_data");
  expect("select[name='report_id']").toHaveValue("7");
});

test("hides zero rows, folds branches, searches and sorts in the browser", async () => {
  const options = {
    company_ids: [1],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [],
    landscape_pdf: false,
    wide_display_by_default: false,
    period_type: "year",
    report_id: false,
    reports: [{id: 7, name: "Balance Abreviado"}],
    target_move: "posted",
  };
  const row = (index, label, val, parent_index, level) => ({
    index,
    label,
    level,
    parent_index,
    has_children: false,
    is_zero: !val,
    cells: [{val, val_r: String(val ?? "")}],
  });
  const body = [
    row(0, "Activo", null, null, 0),
    row(1, "Caja", 5, 0, 1),
    row(2, "Bancos", 20, 0, 1),
    row(3, "Deudores", 0, 0, 1),
    row(4, "Pasivo", null, null, 0),
    row(5, "Vacío", 0, 4, 1),
  ];
  body[0].has_children = body[4].has_children = true;
  let reportCalls = 0;
  mockService("orm", {
    call(model, method) {
      if (method === "get_options") {
        return options;
      }
      reportCalls++;
      return {
        options: {...options, report_id: 7, instance_id: 42},
        report: {body, header: [{cols: [{colspan: 1, label: "2026"}]}], notes: {}},
      };
    },
  });
  const labels = () =>
    [...document.querySelectorAll(".o_list_table tbody tr td:first-child")].map((td) =>
      td.textContent.trim()
    );

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);
  await contains("select[name='report_id']").select("7");
  expect(labels()).toEqual(["Activo", "Caja", "Bancos", "Deudores", "Pasivo", "Vacío"]);

  // Ocultar ceros: sin nueva llamada al servidor; Pasivo desaparece al no tener importes.
  await contains("input[name='hide_zero']").click();
  expect(reportCalls).toBe(1);
  expect(labels()).toEqual(["Activo", "Caja", "Bancos"]);
  await contains("input[name='hide_zero']").click();

  // Plegar una rama.
  await contains(".o_xt_fold_all").click();
  expect(labels()).toEqual(["Activo", "Pasivo"]);
  await contains(".o_xt_unfold_all").click();
  expect(labels()).toHaveLength(6);

  // Buscar conserva ancestros.
  await contains(".o_xt_search").edit("banc", {confirm: false});
  expect(labels()).toEqual(["Activo", "Bancos"]);
  await contains(".o_xt_search").clear({confirm: false});

  // Ordenar por la columna: ascendente y luego descendente.
  await contains("th.o_xt_sortable").click();
  expect(labels().slice(0, 4)).toEqual(["Activo", "Deudores", "Caja", "Bancos"]);
  await contains("th.o_xt_sortable").click();
  expect(labels().slice(0, 4)).toEqual(["Activo", "Bancos", "Caja", "Deudores"]);
  expect(reportCalls).toBe(1);
});

test("journals are chosen from a dropdown grouped by company and reports can be mailed", async () => {
  const options = {
    company_ids: [1, 2],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [
      {id: 3, name: "Bank", company_id: 1, company_name: "Company A"},
      {id: 4, name: "Sales", company_id: 1, company_name: "Company A"},
      {id: 5, name: "Cash", company_id: 2, company_name: "Company B"},
    ],
    landscape_pdf: false,
    wide_display_by_default: false,
    period_type: "year",
    report_id: false,
    reports: [{id: 7, name: "Balance Abreviado"}],
    target_move: "posted",
  };
  const calls = [];
  mockService("orm", {
    call(model, method, args) {
      calls.push([method, args[0]]);
      if (method === "get_options") {
        return {...options, ...args[0]};
      }
      if (method === "action_send_by_mail") {
        // The real action opens the mail composer; a close action keeps the test light.
        return {type: "ir.actions.act_window_close"};
      }
      return {
        options: {...options, ...args[0], report_id: 7, instance_id: 42},
        report: {body: [], header: [], notes: {}},
      };
    },
  });

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);
  expect(".o_xt_journal_toggle").toHaveText(/Todos los diarios/);
  expect(".o_xt_send_mail").toHaveCount(0);

  await contains(".o_xt_journal_toggle").click();
  expect(".o_xt_journal_menu .dropdown-header").toHaveCount(2);
  expect(".o_xt_journal_menu .dropdown-header:first").toHaveText("Company A");
  expect(".o_xt_journal_item").toHaveCount(3);
  await contains(".o_xt_journal_item:contains('Bank')").click();
  expect(calls.at(-1)[1].journal_ids).toEqual([3]);
  expect(".o_xt_journal_toggle").toHaveText(/Bank/);

  await contains("select[name='report_id']").select("7");
  await contains(".o_xt_send_mail").click();
  expect(calls.at(-1)[0]).toBe("action_send_by_mail");
  expect(calls.at(-1)[1]).toBe(42);
});

test("forecast reports hide the period, comparison and journal controls", async () => {
  const options = {
    company_ids: [1],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [{id: 1, name: "Ventas", company_id: 1, company_name: "Mi empresa"}],
    landscape_pdf: false,
    wide_display_by_default: false,
    period_type: "year",
    report_id: false,
    reports: [
      {id: 7, name: "Balance Abreviado"},
      {id: 10, name: "Flujo de caja"},
    ],
    target_move: "posted",
  };
  mockService("orm", {
    call(model, method, args) {
      if (method === "get_options") {
        return {...options, ...args[0]};
      }
      const report_id = args[0].report_id;
      return {
        options: {
          ...options,
          ...args[0],
          forecast: report_id === 10,
          instance_id: 42,
        },
        report: {body: [], header: [], notes: {}},
        unposted_count: 0,
      };
    },
  });

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);
  await contains("select[name='report_id']").select("7");
  expect("select[name='period_type']").toHaveCount(1);
  expect("select[name='comparison']").toHaveCount(1);
  expect(".o_xt_journal_toggle").toHaveCount(1);

  await contains("select[name='report_id']").select("10");
  expect("select[name='period_type']").toHaveCount(0);
  expect("select[name='comparison']").toHaveCount(0);
  expect(".o_xt_period_nav").toHaveCount(0);
  expect(".o_xt_journal_toggle").toHaveCount(0);
  expect("select[name='report_id']").toHaveCount(1);

  await contains("select[name='report_id']").select("7");
  expect("select[name='period_type']").toHaveCount(1);
  expect(".o_xt_journal_toggle").toHaveCount(1);
});

test("rounded cell text scales only clean numbers", () => {
  const format = (value, digits) => `${value.toFixed(digits)}`;
  expect(roundedCellText({val: 12345.67, val_r: "12.345,67"}, "thousands", format)).toBe("12");
  expect(roundedCellText({val: -2500000, val_r: "-2.500.000,00"}, "millions", format)).toBe("-2.50");
  expect(roundedCellText({val: 12345.67, val_r: "12.345,67"}, "none", format)).toBe("12.345,67");
  // Percentages, empty cells and text are left alone.
  expect(roundedCellText({val: 0.25, val_r: "25,00 %"}, "thousands", format)).toBe("25,00 %");
  expect(roundedCellText({val: null, val_r: ""}, "thousands", format)).toBe("");
  expect(roundedCellText({val: 5, val_r: "n/a"}, "thousands", format)).toBe("n/a");
});
