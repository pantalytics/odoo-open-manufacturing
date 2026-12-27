# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo import models
from odoo.fields import Command


class MrpProduction(models.Model):
    """What an order has of a version, kits included: to see what was changed by hand, and to move to another one."""

    _inherit = "mrp.production"

    def _pan_parts(self, bom, kits=None):
        """What a new order for this amount gets: {component line: (amount, operation)} and the operations. `kits`: the
        versions of the kits this order was made with, they can have been replaced as well."""
        kits = kits or bom.browse()
        never = self.never_product_template_attribute_value_ids
        current = bom.preload_phantom_boms(
            (bom | kits).bom_line_ids.product_id,
            picking_type=bom.picking_type_id,
            company_id=bom.company_id.id,
        )
        amounts = defaultdict(float)
        operation_of = {}
        operations = bom.operation_ids.browse()

        def kit_of(product):
            used = kits.filtered(
                lambda k: (
                    k.product_id == product
                    or (
                        not k.product_id
                        and k.product_tmpl_id == product.product_tmpl_id
                    )
                )
            )
            return used[:1] or current.get(product, bom.browse())

        def visit(version, product, times, parent, above):
            nonlocal operations
            if not parent or parent.bom_id.operation_ids != version.operation_ids:
                operations |= version.operation_ids.filtered(
                    lambda o: not o._skip_operation_line(product, never)
                )
            for line in version.bom_line_ids:
                if line._skip_bom_line(product, never):
                    continue
                amount = times * line.product_qty
                kit = kit_of(line.product_id) - above
                if kit:
                    amount = line.product_uom_id._compute_quantity(
                        amount / kit.product_qty, kit.product_uom_id, round=False
                    )
                    visit(kit, line.product_id, amount, line, above | kit)
                elif line.product_id.type == "consu":
                    amounts[line] += amount
                    operation_of[line] = line.operation_id or (
                        parent.operation_id if parent else operations.browse()
                    )

        visit(
            bom, self.product_id, self._pan_times(bom), bom.bom_line_ids.browse(), bom
        )
        return {
            line: (amount, operation_of[line]) for line, amount in amounts.items()
        }, operations

    def _pan_times(self, bom):
        """How many times this version is made in the order."""
        amount = self.product_uom_id._compute_quantity(
            self.product_qty, bom.product_uom_id, round=False
        )
        return amount / bom.product_qty

    # -- changed by hand ------------------------------------------------------------------------

    def _pan_changed_by_hand(self):
        """What the order has and its version does not say, or the other way around. Going to the new version would throw
        it away."""
        order = self.sudo()._origin
        bom = order.bom_id
        kits = (
            order.move_raw_ids.bom_line_id.bom_id
            | order.workorder_ids.operation_id.bom_id
        ).filtered(lambda b: b.type == "phantom") - bom
        lines, operations = order._pan_parts(bom, kits)
        if order._pan_other_workorders(operations):
            return self.env._("Work orders changed")
        amounts = {line: amount for line, (amount, _operation) in lines.items()}
        if order._pan_other_amounts(order.move_raw_ids, "bom_line_id", amounts):
            return self.env._("Components changed")
        never = order.never_product_template_attribute_value_ids
        times = order._pan_times(bom)
        byproducts = bom.byproduct_ids.filtered(
            lambda b: not b._skip_byproduct_line(order.product_id, never)
        )
        amounts = {line: times * line.product_qty for line in byproducts}
        moves = order.move_byproduct_ids
        if order._pan_other_amounts(moves, "byproduct_id", amounts) or any(
            round(move.cost_share - move.byproduct_id.cost_share, 2) for move in moves
        ):
            return self.env._("By-products changed")
        return ""

    def _pan_other_workorders(self, operations):
        workorders = self.workorder_ids
        if workorders.operation_id != operations or len(workorders) != len(operations):
            return True
        for workorder in workorders:
            place = workorder.operation_id.workcenter_id
            if self.is_planned:  # Odoo takes the one that is free first
                place |= place.alternative_workcenter_ids
            if workorder.workcenter_id not in place:
                return True
        return False

    def _pan_other_amounts(self, moves, field, amounts):
        """Another product, another amount, one more or one less than its version says."""
        there = defaultdict(moves.browse)
        for move in moves.filtered(lambda m: m.state != "cancel"):
            line = move[field]
            if line not in amounts or line.product_id != move.product_id:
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

    def _pan_link_rest(self):
        """What Odoo's own Update BoM leaves out: the work orders of kits, and the line of a by-product that stays the
        same."""
        if self.state == "draft":
            # Odoo made it again as a new one, the work orders in another order.
            self._resequence_workorders()
            return
        lines, operations = self._pan_parts(self.bom_id)
        for move in self.move_raw_ids:
            operation = lines.get(move.bom_line_id, (0, move.operation_id))[1]
            if move.operation_id != operation:
                move.operation_id = operation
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
                for operation in operations - self.workorder_ids.operation_id
            ]
        )
        # In the order of a new one, so nothing waits for what comes after it now.
        self.workorder_ids.blocked_by_workorder_ids = [Command.clear()]
        self._resequence_workorders()
        self._link_workorders_and_moves()
        for move in self.move_byproduct_ids:
            if move.byproduct_id.bom_id != self.bom_id:
                move.byproduct_id = self.bom_id.byproduct_ids.filtered(
                    lambda b, move=move: b.product_id == move.product_id
                )[:1]

    def _pan_component_moves(self):
        """With those of the transfer that brings them."""
        moves = self.move_raw_ids | self.move_raw_ids.move_orig_ids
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
                    "lot_id": line.lot_id.id,
                    "package_id": line.package_id.id,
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
        there._action_assign()
