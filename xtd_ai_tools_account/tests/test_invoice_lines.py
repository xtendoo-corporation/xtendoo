from odoo.tests import tagged

from .common import XtdAiAccountCase

TOOL = "search_invoice_lines"


@tagged("post_install", "-at_install")
class TestInvoiceLines(XtdAiAccountCase):
    def setUp(self):
        super().setUp()
        self.product = self.env["product.product"].create(
            {"name": "Pieza Facturada", "type": "consu"}
        )
        self.sale = self.make_move(
            "out_invoice", self.customer, 100, "2026-07-31", name="Venta de pieza"
        )
        self.bill = self.make_move(
            "in_invoice", self.vendor, 40, "2026-07-31", name="Compra de pieza"
        )
        self.bill.invoice_line_ids.write({"product_id": self.product.id})
        self.draft = self.make_move(
            "out_invoice", self.customer, 7, "2026-07-31", post=False
        )
        self.other = self.make_move(
            "out_invoice", self.customer, 9, "2026-07-31", company=self.company2
        )

    def lines(self, user, args=None, **kw):
        """One run per user and test (the gateway allows a single active run)."""
        runs = self.__dict__.setdefault("_runs", {})
        if user.id not in runs:
            runs[user.id] = self.start_run(user)[0]
        return self.agent_call(user, runs[user.id], TOOL, args or {}, **kw)

    def test_visibility(self):
        for user, expected in (
            (self.biller, True),
            (self.reader, True),
            (self.nobody, False),
        ):
            run, _token = self.start_run(user)
            _status, response = self.rpc(user, run, "tools/list", {})
            names = {t["name"] for t in response["result"]["tools"]}
            self.assertEqual(TOOL in names, expected, user.login)

    def test_hidden_tool_is_not_callable(self):
        run, _token = self.start_run(self.nobody)
        _status, response = self.rpc(
            self.nobody, run, "tools/call", {"name": TOOL, "arguments": {}}
        )
        self.assertEqual(response["error"]["code"], -32601)

    def test_lines_across_invoices(self):
        result = self.lines(self.biller)
        invoices = {r["invoice"]["id"] for r in result["data"]["items"]}
        self.assertEqual(invoices, {self.sale.id, self.bill.id, self.draft.id})

    def test_filters(self):
        result = self.lines(self.biller, {"move_type": "vendor_bill"})
        self.assertEqual(
            {r["invoice"]["id"] for r in result["data"]["items"]}, {self.bill.id}
        )
        result = self.lines(self.biller, {"product": str(self.product.id)})
        rows = result["data"]["items"]
        self.assertEqual([r["invoice"]["id"] for r in rows], [self.bill.id])
        self.assertEqual(
            rows[0]["price_unit"]["amount"], self.bill.invoice_line_ids.price_unit
        )
        result = self.lines(self.biller, {"state": "draft"})
        self.assertEqual(
            {r["invoice"]["id"] for r in result["data"]["items"]}, {self.draft.id}
        )
        result = self.lines(self.biller, {"partner_query": "Aging SA"})
        self.assertEqual(
            {r["invoice"]["id"] for r in result["data"]["items"]},
            {self.sale.id, self.draft.id},
        )

    def test_isolated_by_company(self):
        result = self.lines(self.biller2, cids=[self.company2.id])
        self.assertEqual(
            {r["invoice"]["id"] for r in result["data"]["items"]}, {self.other.id}
        )

    def test_description_is_untrusted(self):
        result = self.lines(self.biller, {"product": str(self.product.id)})
        self.assertIn("untrusted_text", result["data"]["items"][0]["description"])

    def test_body_respects_record_rules(self):
        run, _token = self.start_run(self.biller)
        env = self.tool_env(self.biller, run)
        tools = self.env["xtd.ai.toolbox"]._xtd_ai_tools()
        result = env["xtd.ai.toolbox"]._xtd_ai_execute(tools[TOOL], {})
        ids = {r["invoice"]["id"] for r in result["data"]["items"]}
        self.assertIn(self.sale.id, ids)
        self.assertNotIn(self.other.id, ids)
