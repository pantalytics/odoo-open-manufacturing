# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import Counter, defaultdict

from odoo import api, models

# What of a component says its line in the version.
OF_THE_LINE = (
    "bom_line_id",
    "product_uom_qty",
    "operation_id",
    "sequence",
    "manual_consumption",
)


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    @api.model
    def _bom_find(self, products, picking_type=None, company_id=False, bom_type=False):
        """`pan_kits`: the versions of the kits an order was made with, instead of those of now."""
        found = super()._bom_find(products, picking_type, company_id, bom_type)
        kits = self.browse(self.env.context.get("pan_kits", ()))
        for kit in (
            kits.sorted(lambda k: k.product_id.id) if bom_type == "phantom" else ()
        ):
            for product in products & (
                kit.product_id or kit.product_tmpl_id.product_variant_ids
            ):
                found[product] = kit
        return found


class StockMove(models.Model):
    _inherit = "stock.move"

    def _pan_follow_line(self, vals):
        """Odoo takes what is less from the transfer before it when that is of the same line, and makes a return of it
        when it is not."""
        line = vals.get("bom_line_id", self.bom_line_id.id)
        self.move_orig_ids.filtered(
            lambda m: (
                m.location_id.usage == "internal" and m.state not in ("done", "cancel")
            )
        ).bom_line_id = line
        self.write(vals)


class MrpProduction(models.Model):
    """What an order has of a version, kits included: to see what was changed by hand, and to move to another one."""

    _inherit = "mrp.production"

    def _pan_fresh(self, bom, kits=None):
        """What Odoo gives a new order for this amount: the operations, one for each time they are done, and the lines
        of components and by-products as (line, amount, operation). `kits`: the versions of the kits this order was
        made with, they can have been replaced as well."""
        bom = bom.with_context(pan_kits=(kits or bom.browse()).ids)
        never = self.never_product_template_attribute_value_ids
        times = self._pan_times(bom)
        boms, lines = bom.explode(
            self.product_id,
            times,
            picking_type=bom.picking_type_id,
            never_attribute_values=never,
        )
        operations = []
        for version, data in boms:
            parent = data["parent_line"] or bom.bom_line_ids.browse()
            if parent and parent.bom_id.operation_ids == version.operation_ids:
                continue
            product = parent.product_id or data["product"]
            operations += version.operation_ids.filtered(
                lambda o, product=product: not o._skip_operation_line(product, never)
            )
        components = [
            (
                line,
                data["qty"],
                line.operation_id
                or (data["parent_line"] or bom.bom_line_ids.browse()).operation_id,
            )
            for line, data in lines
            if line.product_id.type == "consu"
        ]
        byproducts = [
            (line, times * line.product_qty, line.operation_id)
            for line in bom.byproduct_ids
            if not line._skip_byproduct_line(self.product_id, never)
        ]
        return operations, components, byproducts

    def _pan_times(self, bom):
        """How many times this version is made in the order."""
        amount = self.product_uom_id._compute_quantity(
            self.product_qty, bom.product_uom_id, round=False
        )
        return amount / bom.product_qty

    # -- changed by hand ------------------------------------------------------------------------

    def _pan_changed_by_hand(self):
        """What the order has and a new order of its version has not, or the other way around. Going to the new version
        would throw it away."""
        order = self.sudo()._origin
        bom = order.bom_id
        kits = (
            order.move_raw_ids.bom_line_id.bom_id
            | order.workorder_ids.operation_id.bom_id
        ).filtered(lambda b: b.type == "phantom") - bom
        operations, components, byproducts = order._pan_fresh(bom, kits)
        if order._pan_other_workorders(operations):
            return self.env._("Work orders changed")
        if order._pan_other_moves(order.move_raw_ids, components):
            return self.env._("Components changed")
        if order._pan_other_moves(order.move_byproduct_ids, byproducts):
            return self.env._("By-products changed")
        return ""

    def _pan_other_workorders(self, operations):
        # Kits come first, and otherwise as they are in the bill of materials.
        operations = sorted(operations, key=lambda o: o.bom_id.type != "phantom")
        workorders = self.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        if [w.operation_id.id for w in workorders] != [o.id for o in operations]:
            return True
        for workorder in workorders:
            operation = workorder.operation_id
            place = operation.workcenter_id
            if self.is_planned:  # Odoo takes the one that is free first
                place |= place.alternative_workcenter_ids
            if workorder.workcenter_id not in place or workorder.name != operation.name:
                return True
            # One that follows the clock is different every day: it goes along, see _pan_move_to.
            if operation.time_mode != "auto" and round(
                workorder.duration_expected - workorder._get_duration_expected(), 1
            ):
                return True
        return False

    def _pan_other_moves(self, moves, parts):
        """Another product, amount, operation, place or cost share, one more or one less than its version says."""
        amounts, operations = defaultdict(float), defaultdict(set)
        for line, amount, operation in parts:
            amounts[line] += amount
            operations[line].add(operation)
        there = defaultdict(moves.browse)
        for move in moves.filtered(lambda m: m.state != "cancel"):
            line = move.bom_line_id or move.byproduct_id
            if (
                line not in amounts
                or line.product_id != move.product_id
                or move.operation_id not in operations[line]
            ):
                return True
            if move.raw_material_production_id:
                # The tablet turns it on for what has lots, at every tap: that says nothing about the order.
                other = move.location_id != self.location_src_id or (
                    move.has_tracking == "none"
                    and move.manual_consumption != bool(line.operation_id)
                )
            else:
                other = (
                    move.location_dest_id != self.location_dest_id
                    or round(move.cost_share - line.cost_share, 2)
                    or any(one.lot_id or one.lot_name for one in move.move_line_ids)
                )
            if other:
                return True
            there[line] |= move
        for line, amount in amounts.items():
            unit = line.product_id.uom_id
            here = there[line]
            has = sum(
                move.product_uom._compute_quantity(
                    move.product_uom_qty, unit, round=False
                )
                for move in here
            )
            should = line.product_uom_id._compute_quantity(amount, unit, round=False)
            # Odoo rounds up for a new order, and to the nearest when it changes one.
            step = max(
                uom._compute_quantity(uom.rounding, unit, round=False)
                for uom in line.product_uom_id | here.product_uom
            )
            if abs(has - should) > step * max(1, len(here)) * 0.999:
                return True
        return False

    # -- to another version ---------------------------------------------------------------------

    def _pan_fill_again(self, bom):
        """What a new order of this version gets, for one that is confirmed. A component that stays keeps its move, and
        so what was reserved, bought or made for it."""
        components, byproducts = self.move_raw_ids, self.move_byproduct_ids
        self.write({"bom_id": bom.id, "consumption": bom.consumption})
        self.workorder_ids.unlink()
        new = [v for v in self._get_moves_finished_values() if v["byproduct_id"]]
        left = components.filtered(lambda m: m.state != "cancel")
        for vals in self._get_moves_raw_values():
            same = left.filtered(
                lambda m, vals=vals: (
                    m.product_id.id == vals["product_id"]
                    and m.product_uom.id == vals["product_uom"]
                )
            ).sorted(lambda m, vals=vals: m.product_uom_qty != vals["product_uom_qty"])
            if same:
                left -= same[0]
                same[0]._pan_follow_line({name: vals[name] for name in OF_THE_LINE})
            else:
                new.append(vals)
        moves = self.env["stock.move"].create(new)
        self.env["mrp.workorder"].with_context(skip_confirm=True).create(
            [
                {
                    "name": operation.name,
                    "operation_id": operation.id,
                    "product_uom_id": self.product_uom_id.id,
                    "production_id": self.id,
                    "state": "blocked",
                    "workcenter_id": operation.workcenter_id.id,
                }
                for operation in self._pan_fresh(bom)[0]
            ]
        )
        gone = left | byproducts
        for move in gone:  # so the transfer before it brings less
            move._pan_follow_line({"product_uom_qty": 0})
        gone.with_context(skip_mo_check=True)._action_cancel()
        gone.unlink()
        # As action_confirm does.
        (moves & self.move_raw_ids)._adjust_procure_method()
        moves._action_confirm(merge=False)
        self.workorder_ids._action_confirm()
        self.workorder_ids._set_cost_mode()
        self.env.add_to_compute(self._fields["date_finished"], self)
        (moves & self.move_raw_ids)._trigger_scheduler()

    def _pan_ordered(self):
        """The components that are bought or made for this order. A request for quotation has no receipt yet: Odoo follows the
        order as long as it is a draft, and leaves one alone that was sent or waits for approval."""

        def is_ordered(move):
            before = move.browse(move._rollup_move_origs())
            if before.filtered(
                lambda m: m.location_id.usage != "internal" and m.state != "cancel"
            ):
                return True
            moves = (move | before).sudo()
            if "created_purchase_line_ids" not in moves._fields:
                return False
            lines = moves.created_purchase_line_ids
            return bool(lines.filtered(lambda x: x.state not in ("draft", "cancel")))

        return self.move_raw_ids.filtered(is_ordered)

    def _pan_orders_other(self, bom):
        """The new version needs another amount of what is bought or made for this order."""
        ordered = self._pan_ordered()
        if not ordered:
            return False
        has = [(m.product_id, m.product_uom, m.product_uom_qty) for m in ordered]
        needs = [
            (line.product_id, line.product_uom_id, line.product_uom_id.round(amount))
            for line, amount, _operation in self._pan_fresh(bom)[1]
            if line.product_id in ordered.product_id
        ]
        return Counter(has) != Counter(needs)

    def _pan_component_moves(self):
        """With those of the transfer that brings them. What is bought or made for this order stays as it is."""
        moves = self.move_raw_ids - self._pan_ordered()
        moves |= moves.move_orig_ids
        return moves.filtered(lambda m: m.state not in ("draft", "done", "cancel"))

    def _pan_reserved(self):
        """What is reserved, by lot, place, package and owner: somebody can have chosen it."""
        return [
            {
                "move": line.move_id,
                "place": line.move_id.location_id,
                "product": line.product_id,
                "quantity": line.quantity_product_uom,
                "vals": {
                    "location_id": line.location_id.id,
                    "location_dest_id": line.location_dest_id.id,
                    "lot_id": line.lot_id.id,
                    "package_id": line.package_id.id,
                    "result_package_id": line.result_package_id.id,
                    "owner_id": line.owner_id.id,
                },
            }
            for line in self._pan_component_moves().move_line_ids
            if line.quantity_product_uom
        ]

    def _pan_reserve_again(self, reserved):
        """The same as before, as far as the new version needs it. Odoo chooses the rest."""
        there = self._pan_component_moves()
        there._do_unreserve()
        for one in reserved:
            product, left = one["product"], one["quantity"]
            moves = there.filtered(
                lambda m, one=one: (
                    m.product_id == one["product"] and m.location_id == one["place"]
                )
            )
            same = moves & one["move"].exists()
            for move in same | moves:
                needs = move.product_qty - sum(
                    move.move_line_ids.mapped("quantity_product_uom")
                )
                take = product.uom_id.round(min(left, needs))
                if product.uom_id.compare(take, 0) <= 0 or (
                    product.tracking == "serial" and product.uom_id.compare(take, 1)
                ):
                    continue
                self.env["stock.move.line"].create(
                    {**move._prepare_move_line_vals(quantity=take), **one["vals"]}
                )
                left -= take
        for move in there.filtered(lambda m: m.move_line_ids and not m.move_orig_ids):
            # In the unit of the product: Odoo rounds the rest of a dozen.
            needs = move.product_qty - sum(
                move.move_line_ids.mapped("quantity_product_uom")
            )
            if move.product_id.uom_id.compare(needs, 0) > 0:
                move._update_reserved_quantity(needs, move.location_id, strict=False)
        there._action_assign()
