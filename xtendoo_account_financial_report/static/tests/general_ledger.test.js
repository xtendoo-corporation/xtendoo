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

import "@xtendoo_account_financial_report/components/general_ledger/general_ledger";

defineMailModels();

defineActions([
  {
    id: 1,
    name: "General Ledger",
    tag: "xtendoo_general_ledger",
    type: "ir.actions.client",
  },
]);

const OPTIONS = {
  period_type: "year",
  period_shift: 0,
  date_from: "2026-01-01",
  date_to: "2026-12-31",
  target_move: "posted",
  journal_ids: [],
  hide_zero: true,
  search: "",
  currency: "EUR",
  journals: [{id: 3, name: "Bank", company_id: 1, company_name: "My Company"}],
};

test("shows accounts, loads lines on demand, filters reload", async () => {
  mockService("orm", {
    call(model, method, args) {
      expect.step(`${model}.${method}`);
      if (method === "get_accounts") {
        return {
          options: {
            ...OPTIONS,
            ...args[0],
            comparison_ranges: args[0].comparison && args[0].comparison !== "none" ? [{date_from: "2025-01-01", date_to: "2025-12-31"}] : [],
          },
          accounts: [
            {id: 5, code: "572000", name: "Bancos", initial: 100, debit: 50, credit: 20, balance: 130, comparisons: (!args[0].comparison || args[0].comparison === "none") ? [] : [90], has_lines: true},
            {id: 6, code: "600000", name: "Compras", initial: 0, debit: 20, credit: 50, balance: -30, comparisons: (!args[0].comparison || args[0].comparison === "none") ? [] : [-10], has_lines: true},
          ],
          totals: {initial: 100, debit: 70, credit: 70, balance: 100, comparisons: (!args[0].comparison || args[0].comparison === "none") ? [] : [80]},
          unposted_count: 3,
        };
      }
      return {
        lines: [
          {id: args[2] + 1, move_id: 9, date: "2026-03-05", move_name: "BNK/1", journal: "BNK", partner: "Acme", label: "Pago", ref: "", matching: "", debit: 50, credit: 0, balance: 150},
        ],
        has_more: args[2] === 0,
        offset: 1,
        initial: 100,
      };
    },
  });

  await mountWithCleanup(WebClient);
  await getService("action").doAction(1);

  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_account").toHaveCount(2);
  expect(".o_xt_gl_account:first").toHaveText(/572000/);
  expect(".o_xt_gl_line").toHaveCount(0);
  expect(".o_xt_gl_total").toHaveCount(1);
  expect(".o_xt_unposted").toHaveText(/sin publicar/);
  expect(".o_xt_gl_unposted_view").toHaveCount(1);

  expect(".o_xt_gl_move_lines").toHaveCount(2);
  await contains(".o_xt_gl_account:first").click();
  expect.verifySteps(["xtd.general.ledger.get_lines"]);
  expect(".o_xt_gl_initial").toHaveCount(1);
  expect(".o_xt_gl_line").toHaveCount(1);
  expect(".o_xt_gl_line").toHaveText(/BNK\/1/);
  expect(".o_xt_gl_load_more").toHaveCount(1);

  await contains(".o_xt_gl_load_more").click();
  expect.verifySteps(["xtd.general.ledger.get_lines"]);
  expect(".o_xt_gl_line").toHaveCount(2);

  await contains(".o_xt_gl_account:first").click();
  expect(".o_xt_gl_line").toHaveCount(0);

  await contains(".o_xt_gl_next").click();
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  await contains("select.o_xt_gl_period").select("custom");
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_date").toHaveCount(2);
  expect(".o_xt_gl_next").toHaveAttribute("disabled");

  expect(".o_xt_gl_comparison_cell").toHaveCount(0);
  await contains("select.o_xt_gl_comparison").select("previous_year");
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_comparison_box").toHaveCount(1);
  expect(".o_xt_gl_comparison_cell").toHaveCount(2);
  expect(".o_xt_gl_comparison_periods").toHaveCount(1);
  await contains("select.o_xt_gl_comparison").select("none");
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_comparison_cell").toHaveCount(0);

  expect(".o_xt_gl_account:first .o_xt_gl_num:last").toHaveText(/130[.,]00/);
  await contains("select.o_xt_gl_rounding").select("thousands");
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_account:first .o_xt_gl_num:last").toHaveText(/^0\s?€?$/);
  expect(".o_xt_gl_title").toHaveText(/miles de/);
  await contains("select.o_xt_gl_rounding").select("none");
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
  expect(".o_xt_gl_filters").toHaveCount(1);
  await contains(".o_xt_gl_filters").click();
  expect(".modal-title").toHaveText("Filtros del libro mayor");
  expect(".modal .o_multi_record_selector").toHaveCount(2);
  await contains(".modal .o_xt_gl_filters_apply").click();
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);

  await contains(".o_xt_gl_hide_zero").click();
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);

  await contains(".o_xt_gl_journal_toggle").click();
  await contains(".o_xt_gl_journal_item").click();
  expect.verifySteps(["xtd.general.ledger.get_accounts"]);
});
