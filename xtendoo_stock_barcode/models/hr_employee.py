# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import _, api, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def xt_barcode_check_pin(self, pin):
        """Identifica a un empleado por su PIN para trabajar en la PDA de almacén.

        El PIN solo lo puede leer RRHH, así que la búsqueda se hace con sudo y solo se
        devuelve el id y el nombre del empleado."""
        pin = (pin or "").strip()
        employee = self.browse()
        if pin:
            employee = self.sudo().search(
                [("pin", "=", pin), ("company_id", "in", [self.env.company.id, False])],
                limit=1,
            )
        if not employee:
            raise UserError(_("PIN incorrecto. Compruebe su PIN de empleado e inténtelo de nuevo."))
        return {"id": employee.id, "name": employee.name}
