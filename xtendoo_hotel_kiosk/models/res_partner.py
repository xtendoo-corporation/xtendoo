from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    kiosk_registration_ids = fields.One2many(
        'hotel.kiosk.registration', 'partner_id', string='Registros de kiosco')
    kiosk_registration_count = fields.Integer(compute='_compute_kiosk_registration_count')
    kiosk_source = fields.Char(string='Origen', readonly=True)
    kiosk_consent_date = fields.Datetime(string='Fecha consentimiento sorteo/datos', readonly=True)
    kiosk_marketing_consent = fields.Boolean(string='Acepta comunicaciones comerciales', readonly=True)
    kiosk_marketing_consent_date = fields.Datetime(string='Fecha consentimiento marketing', readonly=True)

    def _compute_kiosk_registration_count(self):
        data = self.env['hotel.kiosk.registration']._read_group(
            [('partner_id', 'in', self.ids)], ['partner_id'], ['__count'])
        counts = {partner.id: count for partner, count in data}
        for partner in self:
            partner.kiosk_registration_count = counts.get(partner.id, 0)
