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
    can_save: true,
    company_ids: [1],
    comparison: "none",
    date_from: "2026-01-01",
    date_to: "2026-12-31",
    hide_zero: false,
    allow_account_details: true,
    display_columns_description: false,
    instance_id: false,
    journal_ids: [],
    journals: [{id: 3, name: "Bank", company_id: 1}],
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
        options: {...options, instance_id: 42},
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
  expect(".o_control_panel .flex-nowrap").toHaveCount(1);
  expect(".o_control_panel .form-select-sm").toHaveCount(3);
  expect("select[name='report_id']").toHaveValue("");
  expect("select[name='report_id'] option:checked").toHaveText("Seleccione un informe");
  expect(".o_control_panel button").toHaveText(/Opciones/);
  expect(".o_control_panel").not.toHaveText(/Generar informe/);
  expect(".o_control_panel").not.toHaveText(/Publicados|Compañías|Ocultar ceros/);
  expect(".o_xt_mis_report").toHaveText(/seleccione un informe/);
  expect(".o_list_table").toHaveCount(0);
  await contains("select[name='report_id']").select("7");
  expect.verifySteps(["mis.report.interactive.get_report_data"]);
  expect(".o_list_table").toHaveText(/Activo/);
  expect(".o_list_table").toHaveText(/1.000,00/);
  await contains("button", {text: "Opciones"}).click();
  expect(".modal-title").toHaveText("Opciones del informe");
  expect(".modal-body").toHaveText(/Solo asientos publicados/);
  expect(".modal-body").toHaveText(/Diarios/);
  expect(".modal-body").toHaveText(/Ocultar líneas con importe cero/);
  expect(".modal-body").not.toHaveText(/Filtro analítico/);
  await contains("button", {text: "Presentación"}).click();
  expect(".modal-body").not.toHaveText(/Ocultar líneas con importe cero/);
  await contains("button", {text: "Cancelar"}).click();
  await contains("select[name='period_type']").select("month");
  expect.verifySteps([]);
  expect("select[name='report_id']").toHaveValue("");
  expect(".o_list_table").toHaveCount(0);
  expect(".o_xt_mis_report").toHaveText(/seleccione un informe/);
});
