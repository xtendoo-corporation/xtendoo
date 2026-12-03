from odoo import api, fields, models


class HotelKioskRegistration(models.Model):
    _name = 'hotel.kiosk.registration'
    _description = 'Registro de cliente desde el kiosco'
    _order = 'create_date desc, id desc'

    partner_id = fields.Many2one('res.partner', string='Cliente', required=True, ondelete='cascade', index=True)
    email = fields.Char(related='partner_id.email', store=True)
    phone = fields.Char(related='partner_id.phone')
    country_id = fields.Many2one(related='partner_id.country_id', store=True)
    campaign_id = fields.Many2one('hotel.kiosk.campaign', string='Sorteo', ondelete='set null', index=True)
    date = fields.Datetime(string='Fecha', default=fields.Datetime.now, required=True)
    marketing_consent = fields.Boolean(string='Acepta marketing')
    consent_text = fields.Text(string='Texto aceptado', readonly=True)
    ip_address = fields.Char(string='IP', readonly=True)
    lead_id = fields.Many2one('crm.lead', string='Oportunidad CRM', readonly=True, ondelete='set null')
    is_winner = fields.Boolean(compute='_compute_is_winner')

    _unique_partner_campaign = models.Constraint(
        'UNIQUE(partner_id, campaign_id)', 'Este cliente ya participa en este sorteo.')

    @api.depends('campaign_id.winner_id')
    def _compute_is_winner(self):
        for rec in self:
            rec.is_winner = bool(rec.campaign_id) and rec.campaign_id.winner_id == rec
