# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.tools.float_utils import float_compare


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    xt_barcode_product_scanned = fields.Boolean(
        string="Producto confirmado por barcode",
        copy=False,
    )
    xt_barcode_source_scanned = fields.Boolean(
        string="Origen confirmado por barcode",
        copy=False,
    )
    xt_barcode_destination_scanned = fields.Boolean(
        string="Destino confirmado por barcode",
        copy=False,
    )
    xt_barcode_tracking_scanned = fields.Boolean(
        string="Lote/serie confirmado por barcode",
        copy=False,
    )
    xt_barcode_package_scanned = fields.Boolean(
        string="Paquete confirmado por barcode",
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("picking_id"):
                picking = self.env["stock.picking"].browse(vals["picking_id"])
                if not vals.get("result_package_id") and picking.xt_barcode_current_package_id:
                    vals["result_package_id"] = picking.xt_barcode_current_package_id.id
                if not vals.get("location_dest_id") and picking.xt_barcode_destination_location_id:
                    vals["location_dest_id"] = picking.xt_barcode_destination_location_id.id
        lines = super().create(vals_list)
        lines.filtered("xt_barcode_product_scanned")._xt_raise_move_demand()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if "quantity" in vals or "xt_barcode_product_scanned" in vals:
            self._xt_raise_move_demand()
        return result

    def _xt_raise_move_demand(self):
        """Si lo escaneado supera la demanda del movimiento, la demanda sube a lo
        escaneado (0/3 → 3/3 → 4/4) en lugar de avisar o impedirlo."""
        for move in self.move_id.filtered(lambda m: m.state not in ("done", "cancel")):
            done = sum(
                move.move_line_ids.filtered(
                    lambda line: line.state != "cancel" and line.xt_barcode_product_scanned
                ).mapped("quantity")
            )
            rounding = move.product_uom.rounding or move.product_id.uom_id.rounding or 0.01
            if float_compare(done, move.product_uom_qty, precision_rounding=rounding) > 0:
                move.product_uom_qty = done
