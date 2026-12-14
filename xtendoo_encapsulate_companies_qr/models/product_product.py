from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    # La pestaña QR se hereda de product.template, pero el formulario de
    # product.product (modo primary sobre la misma vista) también la incluye:
    # sus botones necesitan existir como acciones del modelo.
    def action_generate_qr(self):
        return self.product_tmpl_id.action_generate_qr()

    def action_clear_qr(self):
        return self.product_tmpl_id.action_clear_qr()

    def action_print_qr(self):
        return self.product_tmpl_id.action_print_qr()
