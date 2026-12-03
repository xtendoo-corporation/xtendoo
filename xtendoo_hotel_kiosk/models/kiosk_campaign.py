import random

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HotelKioskCampaign(models.Model):
    _name = 'hotel.kiosk.campaign'
    _description = 'Sorteo del kiosco'
    _inherit = ['mail.thread']
    _order = 'date_start desc, id desc'

    name = fields.Char(string='Sorteo', required=True, tracking=True)
    prize = fields.Char(string='Premio', required=True, tracking=True)
    date_start = fields.Date(string='Desde', required=True, default=fields.Date.context_today)
    date_end = fields.Date(string='Hasta', required=True)
    state = fields.Selection(
        [('draft', 'Borrador'), ('running', 'En curso'), ('done', 'Sorteado'), ('cancel', 'Cancelado')],
        default='draft', required=True, tracking=True)
    mailing_list_id = fields.Many2one(
        'mailing.list', string='Lista de Email Marketing',
        help='Los participantes que acepten comunicaciones comerciales se añadirán a esta lista.')
    terms = fields.Html(string='Bases del sorteo')
    registration_ids = fields.One2many('hotel.kiosk.registration', 'campaign_id', string='Participantes')
    registration_count = fields.Integer(compute='_compute_registration_count')
    winner_id = fields.Many2one('hotel.kiosk.registration', string='Ganador', readonly=True, copy=False)
    winner_partner_id = fields.Many2one(related='winner_id.partner_id', string='Contacto ganador')
    draw_date = fields.Datetime(string='Fecha del sorteo', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    _dates_check = models.Constraint('CHECK(date_end >= date_start)', 'La fecha final debe ser posterior a la inicial.')

    @api.depends('registration_ids')
    def _compute_registration_count(self):
        data = self.env['hotel.kiosk.registration']._read_group(
            [('campaign_id', 'in', self.ids)], ['campaign_id'], ['__count'])
        counts = {campaign.id: count for campaign, count in data}
        for rec in self:
            rec.registration_count = counts.get(rec.id, 0)

    @api.model
    def _get_active_campaign(self):
        today = fields.Date.context_today(self)
        return self.search([
            ('state', '=', 'running'), ('date_start', '<=', today), ('date_end', '>=', today),
        ], limit=1)

    def action_start(self):
        self.write({'state': 'running'})

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_draw(self):
        self.ensure_one()
        if self.winner_id:
            raise UserError(_('Este sorteo ya tiene ganador.'))
        if not self.registration_ids:
            raise UserError(_('No hay participantes en este sorteo.'))
        winner = random.SystemRandom().choice(self.registration_ids)
        self.write({'winner_id': winner.id, 'draw_date': fields.Datetime.now(), 'state': 'done'})
        self.message_post(body=_('Ganador del sorteo: %(name)s (%(email)s)',
                                 name=winner.partner_id.name, email=winner.partner_id.email or '-'))

    def action_view_registrations(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Participantes'),
            'res_model': 'hotel.kiosk.registration',
            'view_mode': 'list,form',
            'domain': [('campaign_id', '=', self.id)],
            'context': {'default_campaign_id': self.id},
        }
