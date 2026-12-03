from odoo import api, fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    default_partner_id = fields.Many2one(
        'res.partner',
        string="Default Customer",
        help="Cliente que se asigna automáticamente a los pedidos nuevos de este TPV.",
    )

    def get_limited_partners_loading(self, offset=0):
        # Garantiza que el cliente por defecto se carga en el TPV.
        partner_ids = super().get_limited_partners_loading(offset)
        if self.default_partner_id and (self.default_partner_id.id,) not in partner_ids:
            partner_ids.append((self.default_partner_id.id,))
        return partner_ids

    @api.model
    def _load_pos_data_read(self, records, config):
        read_records = super()._load_pos_data_read(records, config)
        if read_records:
            read_records[0]['_default_partner_id'] = config.default_partner_id.id or False
        return read_records
