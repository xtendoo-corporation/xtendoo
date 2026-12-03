from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPosDefaultCustomer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Cliente de mostrador"})
        cls.config = cls.env["pos.config"].create({"name": "TPV cliente defecto"})

    def test_default_customer_is_sent_to_the_pos(self):
        self.config.default_partner_id = self.partner
        data = self.config._load_pos_data_read(self.config, self.config)
        self.assertEqual(data[0]["_default_partner_id"], self.partner.id)

    def test_no_default_customer_sends_false(self):
        data = self.config._load_pos_data_read(self.config, self.config)
        self.assertFalse(data[0]["_default_partner_id"])

    def test_default_customer_is_always_among_the_loaded_partners(self):
        self.config.default_partner_id = self.partner
        loaded = self.config.get_limited_partners_loading()
        self.assertIn((self.partner.id,), loaded)

    def test_setting_is_editable_from_res_config_settings(self):
        settings = self.env["res.config.settings"].create({"pos_config_id": self.config.id})
        settings.pos_default_partner_id = self.partner
        settings.execute()
        self.assertEqual(self.config.default_partner_id, self.partner)
