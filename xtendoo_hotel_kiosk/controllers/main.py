import re

from odoo import fields, http
from odoo.http import request

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

CONSENT_TEXT = (
    'Acepto las bases del sorteo y el tratamiento de mis datos personales por parte '
    'de Hotel Flamero conforme a su política de privacidad.')
MARKETING_TEXT = 'Acepto recibir ofertas y novedades del Hotel Flamero por email.'


class HotelKiosk(http.Controller):

    def _render_form(self, values=None, **extra):
        env = request.env
        spain = env.ref('base.es', raise_if_not_found=False)
        ctx = {
            'countries': env['res.country'].sudo().search([]),
            'default_country': spain,
            'campaign': env['hotel.kiosk.campaign'].sudo()._get_active_campaign(),
            'values': values or {},
            'error': extra.get('error'),
        }
        return request.render('xtendoo_hotel_kiosk.kiosk_page', ctx)

    @http.route('/sorteo', type='http', auth='public', website=False)
    def kiosk(self, **kw):
        return self._render_form()

    @http.route('/sorteo/enviar', type='http', auth='public', website=False,
                methods=['POST'])
    def kiosk_submit(self, **post):
        v = {k: (val or '').strip() for k, val in post.items() if isinstance(val, str)}
        if not v.get('name') or not v.get('lastname') or not EMAIL_RE.match(v.get('email', '')):
            return self._render_form(v, error='Revisa tu nombre, apellidos y correo electrónico.')
        if not post.get('consent'):
            return self._render_form(v, error='Debes aceptar las bases y la política de privacidad para participar.')

        env = request.env
        Partner = env['res.partner'].sudo()
        now = fields.Datetime.now()
        marketing = bool(post.get('marketing'))
        email = v['email'].lower()
        country_id = int(v['country_id']) if v.get('country_id', '').isdigit() else False

        vals = {
            'name': f"{v['name']} {v['lastname']}",
            'email': email,
            'phone': v.get('phone') or False,
            'street': v.get('street') or False,
            'zip': v.get('zip') or False,
            'city': v.get('city') or False,
            'country_id': country_id,
        }
        partner = Partner.search([('email', '=ilike', email)], limit=1)
        if partner:
            # Solo completamos lo que falte, nunca sobrescribimos datos existentes
            update = {k: val for k, val in vals.items() if val and not partner[k]}
        else:
            partner = Partner.create(dict(vals, kiosk_source='Kiosco recepción'))
            update = {}
        update['kiosk_consent_date'] = now
        if marketing:
            update.update(kiosk_marketing_consent=True, kiosk_marketing_consent_date=now)
        partner.write(update)

        campaign = env['hotel.kiosk.campaign'].sudo()._get_active_campaign()
        Registration = env['hotel.kiosk.registration'].sudo()
        domain = [('partner_id', '=', partner.id), ('campaign_id', '=', campaign.id or False)]
        registration = Registration.search(domain, limit=1)
        if not registration:
            registration = Registration.create({
                'partner_id': partner.id,
                'campaign_id': campaign.id or False,
                'marketing_consent': marketing,
                'consent_text': CONSENT_TEXT + (('\n' + MARKETING_TEXT) if marketing else ''),
                'ip_address': request.httprequest.remote_addr,
            })

        if marketing:
            self._create_lead(partner, registration)
        if marketing and campaign.mailing_list_id:
            self._subscribe(partner, campaign.mailing_list_id)
        return request.render('xtendoo_hotel_kiosk.kiosk_thanks', {'campaign': campaign, 'name': v['name']})

    @staticmethod
    def _create_lead(partner, registration):
        """Una oportunidad CRM por cliente que acepta marketing (sin duplicar)."""
        env = request.env
        source = env.ref('xtendoo_hotel_kiosk.utm_source_kiosk')
        Lead = env['crm.lead'].sudo()
        lead = Lead.search([
            ('partner_id', '=', partner.id), ('source_id', '=', source.id),
        ], limit=1)
        if not lead:
            lead = Lead.create({
                'name': f'Kiosco: {partner.name}',
                'partner_id': partner.id,
                'email_from': partner.email,
                'phone': partner.phone,
                'street': partner.street,
                'zip': partner.zip,
                'city': partner.city,
                'country_id': partner.country_id.id,
                'source_id': source.id,
                'tag_ids': [(4, env.ref('xtendoo_hotel_kiosk.crm_tag_kiosk').id)],
                'user_id': False,
            })
        registration.lead_id = lead

    @staticmethod
    def _subscribe(partner, mailing_list):
        Contact = request.env['mailing.contact'].sudo()
        contact = Contact.search([('email', '=ilike', partner.email)], limit=1)
        if not contact:
            contact = Contact.create({'name': partner.name, 'email': partner.email})
        if mailing_list not in contact.list_ids:
            contact.write({'subscription_ids': [(0, 0, {'list_id': mailing_list.id})]})
