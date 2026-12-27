# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import ShopFloorCommon


@tagged("post_install", "-at_install")
class TestBackorderChain(ShopFloorCommon):
    """Whatever happens at each work order: over all orders together the components of what was made there are used once,
    and what comes with it is booked once."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env["product.product"].create
        cls.lamp = Product({"name": "Lamp", "is_storable": True})
        cls.dust = Product({"name": "Dust", "is_storable": True})
        cls.pack_center = cls.env["mrp.workcenter"].create({"name": "Pack"})

    def _steps(self, product, count=3, dust_at=None, components=None, **vals):
        """Sawing, painting and packing; the components are used at the first."""
        bom = self._bom(product, components, **vals)
        if count == 3:
            bom.operation_ids = [
                (0, 0, {"name": "Packing", "workcenter_id": self.pack_center.id})
            ]
        bom.byproduct_ids = [(0, 0, {"product_id": self.dust.id, "product_qty": 3})]
        if dust_at is not None:
            bom.byproduct_ids.operation_id = bom.operation_ids[dust_at]
        return bom

    def _open(self, order):
        return order.production_group_id.production_ids.filtered(
            lambda o: o.state not in ("done", "cancel")
        )

    def _done(self, order, *amounts):
        """(good, failed) of each work order that has something to do, and close."""
        works = order.workorder_ids.filtered(lambda w: w.state != "cancel")
        for workorder, (good, failed) in zip(works, amounts, strict=True):
            self.ok(workorder, "done", qty=good, failed=failed, seen=0, yes=["more"])
        self.ok(works[-1], "close", yes=["backorder", "consumption"])
        self.assertEqual(order.state, "done")
        return self._open(order)

    def _in_stock(self, product):
        return sum(self.quant._gather(product, self.stock).mapped("quantity"))

    def _check(self, sawn, made, product=None):
        self.assertEqual(self._in_stock(self.wood), 1000 - 2 * sawn, "wood")
        self.assertEqual(self._in_stock(self.dust), 3 * sawn, "dust")
        self.assertEqual(self._in_stock(product or self.lamp), made)

    def test_failed_between_in_the_backorder(self):
        """What was sawn before and fails at painting now has its wood in it, and its dust came off."""
        self._steps(self.lamp, dust_at=0)
        order = self._order(self.lamp)
        rest = self._done(order, (5, 0), (2, 0), (2, 0))
        self.assertEqual(rest.workorder_ids.mapped("state")[0], "cancel")
        paint = rest.workorder_ids[1]
        self.assertTrue(self.floor().workorder(paint.id)["components"])
        rest = self._done(rest, (2, 1), (2, 0))
        self.assertEqual(rest.product_qty, 1)
        self._check(sawn=5, made=4)
        self.assertFalse(self._done(rest, (1, 0), (1, 0), (1, 0)))
        self._check(sawn=6, made=5)

    def test_failed_at_the_last_in_the_backorder(self):
        self._steps(self.lamp, count=2, dust_at=0)
        rest = self._done(self._order(self.lamp), (5, 0), (3, 0))
        rest = self._done(rest, (1, 1))
        self._check(sawn=5, made=4)
        self._done(rest, (1, 0), (1, 0))
        self._check(sawn=6, made=5)

    def test_no_backorder_of_the_backorder(self):
        """Two came in sawn and one is finished: the wood of the other one is gone too."""
        self._steps(self.lamp, count=2, dust_at=0)
        rest = self._done(self._order(self.lamp), (5, 0), (3, 0))
        paint = rest.workorder_ids[1]
        self.ok(paint, "done", qty=1, seen=0)
        self.assertEqual(self.tap(paint, "close")["code"], "ask")
        ask = self.tap(paint, "close", yes=["no_backorder"])
        self.assertIn("4 instead of 2", ask["message"])
        self.ok(paint, "close", yes=["no_backorder", "consumption"])
        self.assertFalse(self._open(rest))
        self._check(sawn=5, made=4)

    def test_halfway_twice(self):
        """Less and less of it, at every work order."""
        self._steps(self.lamp, dust_at=0)
        rest = self._done(self._order(self.lamp, 8), (8, 0), (6, 0), (2, 0))
        rest = self._done(rest, (1, 0), (3, 1))
        self.assertEqual(rest.product_qty, 3)
        self.assertEqual(rest.workorder_ids.mapped("state")[0], "ready")
        rest = self._done(rest, (1, 0), (2, 0), (3, 0))
        self.assertFalse(rest)
        self._check(sawn=9, made=8)

    def test_serial_numbers_of_what_is_halfway(self):
        """The work order that has nothing to do counts nothing, and all of it is made."""
        self._steps(self.lamp, count=2, dust_at=0)
        self.lamp.tracking = "serial"
        order = self._order(self.lamp, 4)
        saw, paint = order.workorder_ids
        self.ok(saw, "done", qty=4, seen=0)
        self.ok(paint, "lot", name="A1")
        self.ok(paint, "done", qty=1, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        for names in (["A2", "A3"], ["A4"]):
            order = self._open(order)
            paint = order.workorder_ids[1]
            for name in names:
                self.ok(paint, "lot", name=name)
            self.ok(paint, "done", qty=len(names), seen=0)
            self.ok(paint, "close", yes=["backorder"] if len(names) == 2 else [])
            self.assertEqual(order.state, "done")
            self.assertEqual(order.qty_produced, len(names))
        self.assertFalse(self._open(order))
        self._check(sawn=4, made=4)

    def test_byproduct_of_no_operation_in_the_backorder(self):
        """It goes with what is made, not with what the backorder asks."""
        self._steps(self.lamp, count=2)
        rest = self._done(self._order(self.lamp), (5, 0), (1, 0))
        rest = self._done(rest, (1, 0))
        self.assertEqual(self._in_stock(self.dust), 6)
        self._done(rest, (3, 0))
        self.assertEqual(self._in_stock(self.dust), 15)

    def test_split_in_the_office(self):
        """4 of the 6 are sawn, 1 of those painted: each part of the backorder has its share of them."""
        self._steps(self.lamp, dust_at=0)
        order = self._order(self.lamp, 8)
        saw, paint, pack = order.workorder_ids
        self.ok(saw, "done", qty=6, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(pack, "done", qty=2, seen=0)
        self.ok(pack, "close", yes=["backorder"])
        rest = self._open(order)
        parts = rest._split_productions({rest: [1, 2, 3]})
        there = [o.workorder_ids.mapped("qty_reported_from_previous_wo") for o in parts]
        self.assertEqual(there, [[1, 1, 0], [2, 0, 0], [1, 0, 0]])
        states = [o.workorder_ids[0].state for o in parts]
        self.assertEqual(states, ["cancel", "cancel", "ready"])
        self._done(parts[0], (1, 0))
        self._done(parts[1], (2, 0), (2, 0))
        self._done(parts[2], (2, 0), (3, 0), (3, 0))
        self.assertFalse(self._open(order))
        self._check(sawn=8, made=8)

    def test_operations_beside_each_other(self):
        """Two parts are made apart and put together: a part that failed is made again, and not the other one."""
        bom = self._steps(self.lamp, dust_at=0, allow_operation_dependencies=True)
        first, second, last = bom.operation_ids
        last.blocked_by_operation_ids = first | second
        rest = self._done(self._order(self.lamp), (5, 0), (3, 2), (3, 0))
        states = rest.workorder_ids.mapped("state")
        self.assertEqual(states[:2], ["cancel", "ready"])
        self._done(rest, (2, 0), (2, 0))
        self._check(sawn=5, made=5)

    def test_a_component_added_by_hand(self):
        """As Odoo adds what is on the bill of materials and not on the order: it is not in the backorder, and all of it
        is used here."""
        self._steps(self.lamp, count=2)
        nail = self.env["product.product"].create({"name": "Nail", "is_storable": True})
        self.quant._update_available_quantity(nail, self.stock, 100)
        order = self._order(self.lamp)
        saw, paint = order.workorder_ids
        order.move_raw_ids = [
            (
                0,
                0,
                {
                    "product_id": nail.id,
                    "product_uom_qty": 10,
                    "quantity": 10,
                    "additional": True,
                },
            )
        ]
        move = order.move_raw_ids.filtered(lambda m: m.product_id == nail)
        move.workorder_id = saw
        self.ok(saw, "component", move=move.id, qty=10, seen=10)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close", yes=["backorder", "consumption"])
        rest = self._open(order)
        self.assertNotIn(nail, rest.move_raw_ids.product_id)
        self.assertEqual(self._in_stock(nail), 90)

    def test_a_kit_that_is_in_it_twice(self):
        """The lots of what is halfway go to the line they were scanned for."""
        kit = self.env["product.product"].create({"name": "Kit", "type": "consu"})
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": kit.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [(0, 0, {"product_id": self.glue.id})],
            }
        )
        self._steps(self.lamp, count=2, components=[(kit, 1), (kit, 1)])
        order = self._order(self.lamp)
        saw, paint = order.workorder_ids
        glue = order.move_raw_ids
        self.assertEqual(len(glue), 2)
        for move, lot in zip(glue, ("G1", "G2"), strict=True):
            self.ok(saw, "component", move=move.id, lot=lot, qty=5, seen=0)
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        rest = self._open(order)
        there = [
            [(line.lot_id.name, line.quantity) for line in move.move_line_ids]
            for move in rest.move_raw_ids.sorted("id")
        ]
        self.assertEqual(there, [[("G1", 2)], [("G2", 2)]])
        paint = rest.workorder_ids[1]
        self.ok(paint, "done", qty=2, seen=0)
        self.ok(paint, "close")
        self.assertEqual(self._in_stock(self.glue), 20 - 10)

    def _with_kit(self):
        """4 screws in a kit that is used at Saw."""
        kit, screw = self.env["product.product"].create(
            [
                {"name": "Kit", "type": "consu"},
                {"name": "Screw", "is_storable": True},
            ]
        )
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": kit.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [(0, 0, {"product_id": screw.id, "product_qty": 4})],
            }
        )
        self.quant._update_available_quantity(screw, self.stock, 100)
        desk = self.env["product.product"].create({"name": "Desk", "is_storable": True})
        self._bom(desk, [(kit, 1), (self.wood, 2)])
        return self._order(desk), screw

    def test_parts_of_a_kit_that_are_halfway(self):
        order, screw = self._with_kit()
        saw, paint = order.workorder_ids
        self.ok(saw, "start")
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(paint, "done", qty=3, seen=0)
        self.ok(paint, "close", yes=["backorder"])
        self.assertEqual(self.on_hand(screw), 100 - 12)
        self.finish(self._open(order), 2)
        self.assertEqual(self.on_hand(screw), 100 - 20)
        self.assertEqual(self.on_hand(self.wood), 1000 - 10)

    def test_parts_of_a_kit_in_what_failed(self):
        for place in (0, 1):
            order, screw = self._with_kit()
            saw, paint = order.workorder_ids
            self.ok(saw, "done", qty=5 - (not place), failed=int(not place), seen=0)
            self.ok(paint, "done", qty=4, failed=place, seen=0)
            self.ok(paint, "close", yes=["no_backorder"])
            self.assertEqual(self.on_hand(screw), 100 - 20, "one failed, used too")

    def test_components_picked_first(self):
        """In three steps: what was picked is used, and the pieces wait to be stored."""
        self._steps(self.lamp, dust_at=0)
        self.warehouse.manufacture_steps = "pbm_sam"
        order = self._order(self.lamp)
        picking = order.picking_ids.filtered(lambda p: p.state == "assigned")
        picking.move_ids.picked = True
        picking.button_validate()
        place = order.location_src_id
        rest = self._done(order, (5, 0), (3, 0), (2, 0))
        rest = self._done(rest, (2, 0), (2, 1))
        rest = self._done(rest, (1, 0), (1, 0), (1, 0))
        self.assertFalse(rest)
        # One was made again, of what was not picked for it.
        self.assertEqual(
            sum(self.quant._gather(self.wood, place).mapped("quantity")), -2
        )
        orders = order.production_group_id.production_ids
        stored = orders.move_finished_ids.move_dest_ids.filtered(
            lambda m: m.product_id == self.lamp and m.state != "cancel"
        )
        self.assertEqual(sum(stored.mapped("product_uom_qty")), 5)

    def test_unbuild_one_of_the_backorder(self):
        """What comes back is what is in one."""
        self._steps(self.lamp, count=2, dust_at=0)
        order = self._order(self.lamp)
        rest = self._done(order, (5, 0), (3, 0))
        self._done(rest, (2, 0))
        for one in (order, rest):
            self.env["mrp.unbuild"].create(
                {"mo_id": one.id, "product_id": self.lamp.id, "product_qty": 1}
            ).action_unbuild()
        self._check(sawn=3, made=3)
