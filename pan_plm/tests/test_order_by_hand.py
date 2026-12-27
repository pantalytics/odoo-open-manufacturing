# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import Form, tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestOrderByHand(PlmCommon):
    """Use New Version throws nothing away that somebody did on the order."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        cls.frame, cls.bolt, cls.nut, cls.dust = cls.env["product.product"].create(
            [
                {"name": name, "is_storable": True}
                for name in ("Frame", "Bolt", "Nut", "Dust")
            ]
        )
        for product in (cls.wood, cls.screw, cls.glue, cls.bolt, cls.nut):
            cls.env["stock.quant"]._update_available_quantity(product, cls.stock, 1000)

    def _order(self, quantity=6, confirm=True):
        order = self.env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": quantity,
                "bom_id": self.bom.id,
            }
        )
        if confirm:
            order.action_confirm()
            order.action_assign()
        return order

    def _next(self, bom=None, wood=3):
        bom = bom or self.bom
        change = self._change(bom_id=bom.id, product_tmpl_id=bom.product_tmpl_id.id)
        if wood and bom.product_tmpl_id == self.table.product_tmpl_id:
            self._line(change.new_bom_id, self.wood).product_qty = wood
        change.stage_id = self.ready
        change.action_apply()
        return change.new_bom_id

    def _kit(self):
        """A frame of 2 bolts per frame, welded; and half a frame in every table."""
        kit = self.env["mrp.bom"].create(
            {
                "product_tmpl_id": self.frame.product_tmpl_id.id,
                "type": "phantom",
                "product_qty": 2,
                "bom_line_ids": [
                    Command.create({"product_id": self.bolt.id, "product_qty": 4}),
                    Command.create({"product_id": self.nut.id, "product_qty": 1}),
                ],
                "operation_ids": [
                    Command.create({"name": "Weld", "workcenter_id": self.saw.id})
                ],
            }
        )
        kit.bom_line_ids[0].operation_id = kit.operation_ids
        self.bom.bom_line_ids = [
            Command.create(
                {
                    "product_id": self.frame.id,
                    "product_qty": 1,
                    "operation_id": self.bom.operation_ids[1].id,
                }
            )
        ]
        return kit

    def _picture(self, order):
        """Everything a new order has, to compare with one that went to the new version."""
        self.env.flush_all()
        self.env.invalidate_all()
        moves = order.move_raw_ids.filtered(lambda m: m.state != "cancel")
        return (
            order.workorder_ids.mapped(lambda w: (w.name, w.workcenter_id.name)),
            sorted(
                moves.mapped(
                    lambda m: (
                        m.product_id.name,
                        m.product_uom_qty,
                        m.operation_id.name or "",
                        m.workorder_id.name or "",
                    )
                )
            ),
            [w.blocked_by_workorder_ids.mapped("name") for w in order.workorder_ids],
        )

    # -- kits -----------------------------------------------------------------------------------

    def test_work_orders_of_a_kit(self):
        self._kit()
        draft, confirmed, planned = (
            self._order(confirm=False),
            *(self._order() for _n in range(2)),
        )
        planned.button_plan()
        self.assertEqual(
            confirmed.workorder_ids.mapped("name"), ["Weld", "Cut", "Drill"]
        )
        self.bom = new = self._next()
        (draft | confirmed | planned).action_pan_new_version()
        fresh = self._order()
        for order in (confirmed, planned):
            self.assertEqual(order.bom_id, new)
            self.assertEqual(self._picture(order), self._picture(fresh))
        self.assertEqual(draft.workorder_ids.mapped("name"), ["Weld", "Cut", "Drill"])
        self.assertTrue(all(planned.workorder_ids.mapped("date_start")))
        # And from there to the next one.
        self.bom = self._next(wood=5)
        self.assertFalse(confirmed.pan_keeps_version)
        confirmed.action_pan_new_version()
        self.assertEqual(self._picture(confirmed), self._picture(self._order()))

    def test_kit_that_was_replaced_too(self):
        kit = self._kit()
        order = self._order()
        self._next(kit)
        kit._pan_now().sudo().bom_line_ids[0].product_qty = 6
        self.bom = self._next()
        order.action_pan_new_version()
        self.assertEqual(self._picture(order), self._picture(self._order()))
        bolts = order.move_raw_ids.filtered(lambda m: m.product_id == self.bolt)
        self.assertEqual(bolts.product_uom_qty, 18)

    # -- by hand --------------------------------------------------------------------------------

    def _add_component(self, order):
        order.move_raw_ids = [
            Command.create({"product_id": self.glue.id, "product_uom_qty": 1})
        ]

    def _set(self, records, **vals):
        records[0].write(vals)

    def test_what_was_done_by_hand(self):
        self.bom.byproduct_ids = [
            Command.create({"product_id": self.dust.id, "product_qty": 5})
        ]
        mill = self.env["mrp.workcenter"].create({"name": "Mill"})
        cases = {
            "Work orders changed": [
                lambda o: o.workorder_ids.create(
                    {
                        "name": "Polish",
                        "production_id": o.id,
                        "workcenter_id": self.saw.id,
                        "product_uom_id": o.product_uom_id.id,
                    }
                ),
                lambda o: o.workorder_ids[1].unlink(),
                lambda o: self._set(o.workorder_ids, workcenter_id=mill.id),
            ],
            "Components changed": [
                self._add_component,
                lambda o: self._set(o.move_raw_ids, product_uom_qty=25),
                lambda o: o.move_raw_ids[1].write({"product_uom_qty": 0}),
            ],
            "By-products changed": [
                lambda o: self._set(o.move_byproduct_ids, product_uom_qty=31),
                lambda o: self._set(o.move_byproduct_ids, cost_share=10),
            ],
        }
        orders = []
        for confirm in (True, False):
            for reason, acts in cases.items():
                for act in acts:
                    order = self._order(confirm=confirm)
                    act(order)
                    orders.append((order, reason))
        waits = self._order()
        self.env.flush_all()
        new = self._next()
        before = [self._picture(order) for order, _reason in orders]
        for (order, reason), picture in zip(orders, before, strict=True):
            self.assertEqual(order.pan_keeps_version, reason)
            self.assertFalse(order.pan_new_bom_id)
            with self.assertRaisesRegex(UserError, reason):
                order.action_pan_new_version()
            self.assertEqual(self._picture(order), picture)
        self.assertFalse(waits.pan_keeps_version)
        waits.action_pan_new_version()
        self.assertEqual(waits.bom_id, new)

    def test_nobody_touched_it(self):
        """Another amount, a rest, and amounts that were rounded are not by hand."""
        self.bom.product_qty = 7
        self.screw.uom_id = self.env.ref("uom.product_uom_unit")
        self._line(self.bom, self.screw).product_uom_id = self.env.ref(
            "uom.product_uom_dozen"
        )
        self.bom.byproduct_ids = [
            Command.create({"product_id": self.dust.id, "product_qty": 5})
        ]
        plain, other = self._order(3), self._order(10)
        wizard = Form(
            self.env["change.production.qty"].with_context(default_mo_id=other.id)
        )
        wizard.product_qty = 4
        wizard.save().change_prod_qty()
        orders = plain | other | self._order(5, confirm=False)
        for wood in (3, 5):
            self.bom = self._next(wood=wood)
            for order in orders:
                self.assertFalse(order.pan_keeps_version)
            orders.action_pan_new_version()
            self.assertEqual(orders.bom_id, self.bom)

    # -- lots -----------------------------------------------------------------------------------

    def _lots(self, product, *names, quantity=100):
        lots = self.env["stock.lot"].create(
            [{"name": name, "product_id": product.id} for name in names]
        )
        for lot in lots:
            self.env["stock.quant"]._update_available_quantity(
                product, self.stock, quantity, lot_id=lot
            )
        return lots

    def _reserved(self, order, product):
        lines = order.move_raw_ids.filtered(
            lambda m: m.product_id == product
        ).move_line_ids
        return {line.lot_id.name: line.quantity_product_uom for line in lines}

    def _choose(self, order, product, lots):
        move = order.move_raw_ids.filtered(lambda m: m.product_id == product)
        move._do_unreserve()
        for lot, quantity in lots:
            self.env["stock.move.line"].create(
                {
                    **move._prepare_move_line_vals(quantity=quantity),
                    "lot_id": lot.id,
                }
            )

    def test_lots_that_were_chosen(self):
        self.oak, serial = self.env["product.product"].create(
            [
                {"name": "Oak", "is_storable": True, "tracking": "lot"},
                {"name": "Motor", "is_storable": True, "tracking": "serial"},
            ]
        )
        first, second, third = self._lots(self.oak, "A", "B", "C")
        one = self._lots(serial, "S1", "S2", "S3", "S4", quantity=1)
        self.bom.bom_line_ids = [
            Command.create({"product_id": self.oak.id, "product_qty": 4}),
            Command.create({"product_id": serial.id, "product_qty": 1}),
        ]
        order = self._order(2)
        self.assertEqual(self._reserved(order, self.oak), {"A": 8})
        self._choose(order, self.oak, [(third, 5), (second, 3)])
        self._choose(order, serial, [(one[3], 1), (one[2], 1)])
        change = self._change()
        self._line(change.new_bom_id, self.oak).product_qty = 3
        change.stage_id = self.ready
        change.action_apply()
        order.action_pan_new_version()
        self.assertEqual(self._reserved(order, self.oak), {"C": 5, "B": 1})
        self.assertEqual(self._reserved(order, serial), {"S4": 1, "S3": 1})
        # More than before: the same, and Odoo finds the rest.
        self.bom = change.new_bom_id
        change = self._change()
        self._line(change.new_bom_id, self.oak).product_qty = 5
        change.stage_id = self.ready
        change.action_apply()
        order.action_pan_new_version()
        self.assertEqual(self._reserved(order, self.oak), {"C": 5, "B": 1, "A": 4})
        quants = self.env["stock.quant"].search(
            [("product_id", "=", self.oak.id), ("location_id", "=", self.stock.id)]
        )
        self.assertEqual(
            {q.lot_id: q.reserved_quantity for q in quants},
            {first: 4, second: 1, third: 5},
        )

    def test_lots_of_the_transfer_before_it(self):
        self.warehouse.manufacture_steps = "pbm"
        self.oak = self.env["product.product"].create(
            {"name": "Oak", "is_storable": True, "tracking": "lot"}
        )
        _first, second = self._lots(self.oak, "A", "B")
        self.bom.bom_line_ids = [
            Command.create({"product_id": self.oak.id, "product_qty": 4})
        ]
        order = self._order(2)
        moves = order.picking_ids.move_ids.filtered(lambda m: m.product_id == self.oak)
        moves._do_unreserve()
        self.env["stock.move.line"].create(
            {**moves._prepare_move_line_vals(quantity=8), "lot_id": second.id}
        )
        change = self._change()
        self._line(change.new_bom_id, self.oak).product_qty = 3
        change.stage_id = self.ready
        change.action_apply()
        order.action_pan_new_version()
        lines = order.picking_ids.move_ids.filtered(
            lambda m: m.product_id == self.oak and m.state != "cancel"
        ).move_line_ids
        self.assertEqual(lines.lot_id, second)
        self.assertEqual(sum(lines.mapped("quantity")), 6)
