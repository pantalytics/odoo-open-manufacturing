# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import Counter
from random import Random

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestOrderFresh(PlmCommon):
    """After Use New Version an order is what a new order of that version is with the same choices, or it was refused with
    a reason and nothing on it is different."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        cls.bin, cls.out = cls.env["stock.location"].create(
            [
                {"name": name, "location_id": cls.stock.id}
                for name in ("Bin", "Ready goods")
            ]
        )
        cls.mill = cls.env["mrp.workcenter"].create({"name": "Mill"})
        cls.frame, cls.bolt, cls.nut, cls.dust, cls.chips = cls.env[
            "product.product"
        ].create(
            [
                {"name": name, "is_storable": True}
                for name in ("Frame", "Bolt", "Nut", "Dust", "Chips")
            ]
        )
        cls.bought = cls.wood | cls.screw | cls.glue | cls.bolt | cls.nut
        for product in cls.bought:
            for place in (cls.stock, cls.bin):
                cls.env["stock.quant"]._update_available_quantity(product, place, 10**6)
        cls.dozen = cls.env.ref("uom.product_uom_dozen")
        cls.bom.byproduct_ids = [cls._part(cls.dust, 5, cost_share=10)]

    @classmethod
    def _part(cls, product, quantity, **vals):
        return Command.create(
            {"product_id": product.id, "product_qty": quantity, **vals}
        )

    def _order(self, state="confirmed", quantity=6, **vals):
        order = self.env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "product_qty": quantity,
                "bom_id": self.bom.id,
                "date_start": "2040-01-02 08:00:00",
                **vals,
            }
        )
        if state != "draft":
            order.action_confirm()
            order.action_assign()
        if state == "planned":
            order.button_plan()
        return order

    def _kit(self):
        return self.env["mrp.bom"].create(
            {
                "product_tmpl_id": self.frame.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [self._part(self.bolt, 2), self._part(self.nut, 1)],
                "operation_ids": [
                    Command.create({"name": "Weld", "workcenter_id": self.mill.id})
                ],
            }
        )

    def _next(self, edit=None):
        change = self._change()
        new = change.new_bom_id
        if edit:
            edit(new)
        else:
            self._line(new, self.wood).product_qty = 3
        change.stage_id = self.ready
        change.action_apply()
        self.bom = new
        return new

    def _picture(self, order):
        self.env.flush_all()
        self.env.invalidate_all()
        moves = (order.move_raw_ids | order.move_finished_ids).filtered(
            lambda m: m.state != "cancel"
        )
        coming = Counter()
        for move in order.picking_ids.move_ids.filtered(lambda m: m.state != "cancel"):
            if move.product_uom_qty:
                key = (move.picking_id.picking_type_id.name, move.product_id.name)
                coming[key] += move.product_qty
        reserved = Counter()
        for line in order.move_raw_ids.move_line_ids:
            key = (line.product_id.name, line.lot_id.name, line.location_id.name)
            reserved[key] += line.quantity_product_uom
        planned = order.is_planned
        return {
            "order": (
                order.state,
                order.product_qty,
                order.picking_type_id.name,
                order.location_src_id.name,
                order.location_dest_id.name,
                order.consumption,
                planned or str(order.date_finished),
            ),
            "work orders": [
                (
                    w.name,
                    w.operation_id.id,
                    w.workcenter_id.name,
                    round(w.duration_expected, 2),
                    w.cost_mode,
                    w.state,
                    bool(w.date_start) == planned,
                    w.blocked_by_workorder_ids.mapped("name"),
                )
                for w in order.workorder_ids.sorted("sequence")
            ],
            "moves": sorted(
                (
                    m.product_id.name,
                    round(m.product_uom_qty, 4),
                    m.product_uom.name,
                    m.location_id.name,
                    m.location_dest_id.name,
                    m.operation_id.id or 0,
                    m.workorder_id.operation_id.id or 0,
                    m.bom_line_id.id or m.byproduct_id.id or 0,
                    m.cost_share,
                    m.manual_consumption,
                    m.procure_method,
                    m.sequence,
                    m.state,
                )
                for m in moves
            ),
            "transfers": {key: round(amount, 2) for key, amount in coming.items()},
            # In whole units: Odoo rounds each part of a dozen by itself.
            "reserved": {key: round(amount) for key, amount in reserved.items()},
        }

    def _press(self, order):
        """Use New Version. What it says when the order keeps its version."""
        try:
            with self.env.cr.savepoint():
                order.action_pan_new_version()
        except UserError as error:
            return str(error).removeprefix(f"{order.name}: ")
        return ""

    def _check(self, order, moved, **choices):
        """Say what has to happen: `moved`, or the reason it keeps its version."""
        before = self._picture(order), order.move_raw_ids.ids, order.workorder_ids.ids
        old = order.bom_id
        state = "planned" if order.is_planned else order.state
        reason = self._press(order)
        self.assertEqual(reason, "" if moved is True else moved)
        if reason:
            self.assertEqual(order.bom_id, old)
            now = self._picture(order), order.move_raw_ids.ids, order.workorder_ids.ids
            self.assertEqual(now, before)
            return
        self.assertEqual(order.bom_id, self.bom)
        fresh = self._order(state, order.product_qty, **choices)
        self.assertEqual(self._picture(order), self._picture(fresh))

    # -- one by one -----------------------------------------------------------------------------

    def test_cost_share_of_a_by_product(self):
        confirmed, draft = self._order(), self._order("draft")
        self._next(lambda new: new.byproduct_ids.write({"cost_share": 50}))
        for order in (confirmed, draft):
            self._check(order, True)
            self.assertEqual(order.move_byproduct_ids.cost_share, 50)

    def test_unit_and_operation_of_a_by_product(self):
        order = self._order()
        self._next(
            lambda new: new.byproduct_ids.write(
                {
                    "product_uom_id": self.dozen.id,
                    "operation_id": new.operation_ids[1].id,
                }
            )
        )
        self._check(order, True)

    def test_places_of_the_order(self):
        places = {"location_src_id": self.bin.id, "location_dest_id": self.out.id}
        orders = [
            self._order(state, **places) for state in ("draft", "confirmed", "planned")
        ]
        self._next()
        for order in orders:
            self._check(order, True, **places)
            self.assertEqual(order.location_src_id, self.bin)
            self.assertEqual(order.location_dest_id, self.out)

    def test_another_operation_type(self):
        order = self._order()
        other = self.warehouse.manu_type_id.copy({"name": "Second hall"})
        self._next(lambda new: new.write({"picking_type_id": other.id}))
        self._check(order, "Another operation type")

    def test_expected_duration(self):
        orders = [self._order(state) for state in ("draft", "confirmed", "planned")]
        for order in orders:
            order.workorder_ids[0].duration_expected = 77
        self._next()
        for order in orders:
            self.assertEqual(order.pan_keeps_version, "Work orders changed")
            self._check(order, "Work orders changed")

    def test_expected_duration_from_the_clock(self):
        """It is another one after every order that is done: that is not by hand, and what is on the order stays."""
        self.bom.operation_ids[0].time_mode = "auto"
        orders = [self._order(state) for state in ("draft", "confirmed", "planned")]
        for order in orders:
            order.workorder_ids[0].duration_expected = 77
        for _version in range(2):
            self._next()
            for order in orders:
                self.assertFalse(self._press(order))
                self.assertEqual(
                    order.workorder_ids.mapped("duration_expected"), [77, 60]
                )

    def test_kit_twice(self):
        self._kit()
        self.bom.bom_line_ids = [self._part(self.frame, 1), self._part(self.frame, 2)]
        orders = [self._order(state) for state in ("draft", "confirmed", "planned")]
        names = ["Weld", "Weld", "Cut", "Drill"]
        self.assertEqual(orders[1].workorder_ids.mapped("name"), names)
        missing = self._order()
        missing.workorder_ids[0].unlink()
        self._next()
        for order in orders:
            self._check(order, True)
        self._check(missing, "Work orders changed")

    def _receipt(self, order, product):
        """The receipt of the vendor for this order only, with the lots of the box typed in."""
        need = order.move_raw_ids.filtered(lambda m: m.product_id == product)
        need._do_unreserve()
        need.procure_method = "make_to_order"
        vendor = self.env.ref("stock.stock_location_suppliers")
        receipt = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.in_type_id.id,
                "location_id": vendor.id,
                "location_dest_id": self.stock.id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": need.product_uom_qty,
                            "location_id": vendor.id,
                            "location_dest_id": self.stock.id,
                            "move_dest_ids": [Command.link(need.id)],
                        }
                    )
                ],
            }
        )
        receipt.action_confirm()
        need._recompute_state()
        move = receipt.move_ids
        move.move_line_ids.unlink()
        for name, quantity in (("L-1", 4), ("L-2", need.product_uom_qty - 4)):
            self.env["stock.move.line"].create(
                {**move._prepare_move_line_vals(quantity=quantity), "lot_name": name}
            )
        return move

    def _lines(self, move):
        return move.move_line_ids.mapped(lambda x: (x.id, x.lot_name, x.quantity))

    def test_lots_typed_on_the_receipt(self):
        oak = self.env["product.product"].create(
            {"name": "Oak", "is_storable": True, "tracking": "lot"}
        )
        self.bom.bom_line_ids = [self._part(oak, 1)]
        order, other = self._order(), self._order()
        move, second = self._receipt(order, oak), self._receipt(other, oak)
        lines, lines_second = self._lines(move), self._lines(second)
        before = move.product_uom_qty, move.state
        self.assertEqual(len(lines), 2)
        self._next()
        self.assertFalse(self._press(order))
        self.env.invalidate_all()
        self.assertEqual(self._lines(move), lines)
        self.assertEqual((move.product_uom_qty, move.state), before)
        need = order.move_raw_ids.filtered(lambda m: m.product_id == oak)
        self.assertEqual(need.move_orig_ids, move)
        self.assertEqual(need.state, "waiting")
        # Six are coming and twelve are needed: that is for a planner.
        self._next(lambda new: self._line(new, oak).write({"product_qty": 2}))
        self._check(other, "Components ordered")
        self.assertEqual(other.pan_keeps_version, "Components ordered")
        self.assertEqual(self._lines(second), lines_second)

    def test_made_to_order(self):
        """The order that makes a component for this one stays as it is."""
        self.env.ref("stock.route_warehouse0_mto").active = True
        routes = self.env.ref("stock.route_warehouse0_mto") | self.env.ref(
            "mrp.route_warehouse0_manufacture"
        )
        leg = self.env["product.product"].create(
            {
                "name": "Leg",
                "is_storable": True,
                "route_ids": [Command.set(routes.ids)],
            }
        )
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": leg.product_tmpl_id.id,
                "bom_line_ids": [self._part(self.glue, 1)],
            }
        )
        self.bom.bom_line_ids = [self._part(leg, 4)]
        order, other = self._order(), self._order()
        for one in (order, other):
            self.assertEqual(one._get_children().product_qty, 24)
        self._next()
        self._check(order, True)
        self.assertEqual(order._get_children().product_qty, 24)
        self._next(lambda new: self._line(new, leg).unlink())
        self._check(other, "Components ordered")
        self.assertEqual(other._get_children().product_qty, 24)

    def test_one_that_cannot_be_planned(self):
        """It is as it was, and the others go."""
        planned, other = self._order("planned"), self._order()
        hall = self.env["mrp.workcenter"].create(
            {"name": "Closed", "resource_calendar_id": False}
        )
        self._next(lambda new: new.operation_ids[0].write({"workcenter_id": hall.id}))
        before = self._picture(planned)
        answer = (planned | other).action_pan_new_version()
        self.assertIn("Closed", answer["params"]["message"])
        self.assertEqual(self._picture(planned), before)
        self.assertEqual(other.bom_id, self.bom)

    def test_transfer_with_a_kit(self):
        """What is less for one line leaves the transfer: nothing goes there and comes back."""
        self.warehouse.manufacture_steps = "pbm"
        self._kit()
        self.bom.bom_line_ids = [self._part(self.frame, 1)]
        order = self._order()
        for _version in range(2):
            self._next(
                lambda new: self._line(new, self.screw).write(
                    {"product_qty": self._line(new, self.screw).product_qty / 2}
                )
            )
            self._check(order, True)
        self.assertEqual(len(order.picking_ids), 1)

    # -- anything -------------------------------------------------------------------------------

    def _edit(self, dice):
        """Something else about a version, the way an engineer writes it."""
        product = dice.choice(self.bought | self.frame)

        def edit(new):
            lines, operations = new.bom_line_ids, new.operation_ids
            dice.choice(
                [
                    lambda: lines[-1:].write({"product_qty": dice.randint(1, 9)}),
                    lambda: lines[:1].write({"product_uom_id": self.dozen.id}),
                    lambda: lines[1:2].unlink(),
                    lambda: new.write({"bom_line_ids": [self._part(product, 2)]}),
                    lambda: lines[:1].write(
                        {"operation_id": dice.choice(operations).id}
                    ),
                    lambda: lines[:1].write(
                        {
                            "bom_product_template_attribute_value_ids": [
                                Command.set(dice.choice(self.values).ids)
                            ]
                        }
                    ),
                ]
            )()
            dice.choice(
                [
                    lambda: operations[0].write({"time_cycle_manual": 25}),
                    lambda: operations[0].write({"workcenter_id": self.mill.id}),
                    lambda: operations[0].write({"cost_mode": "estimated"}),
                    lambda: operations[1:].unlink(),
                    lambda: new.write(
                        {
                            "operation_ids": [
                                Command.create(
                                    {
                                        "name": "Sand",
                                        "workcenter_id": self.saw.id,
                                        "sequence": dice.randint(0, 5),
                                    }
                                )
                            ]
                        }
                    ),
                ]
            )()
            dice.choice(
                [
                    lambda: new.byproduct_ids[:1].write(
                        {"cost_share": dice.randint(0, 40)}
                    ),
                    lambda: new.byproduct_ids[:1].write({"product_qty": 7}),
                    lambda: new.byproduct_ids[:1].unlink(),
                    lambda: new.write({"byproduct_ids": [self._part(self.chips, 1)]}),
                    lambda: new.write({"product_qty": dice.randint(1, 3)}),
                    lambda: new.write({"consumption": "strict", "produce_delay": 3}),
                ]
            )()

        return edit

    def _by_hand(self, dice, order):
        """One thing a person did on this order, or nothing."""
        raw, byproduct = order.move_raw_ids, order.move_byproduct_ids
        workorder = order.workorder_ids
        acts = [
            ("Work orders changed", lambda: workorder[0].write({"name": "Mine"})),
            (
                "Work orders changed",
                lambda: workorder[-1].write({"duration_expected": 77}),
            ),
            ("Work orders changed", lambda: workorder[0].unlink()),
        ]
        if raw:
            acts += [
                ("Components changed", lambda: raw[0].write({"product_uom_qty": 999})),
                (
                    "Components changed",
                    lambda: raw[0].write(
                        {
                            "location_id": (
                                self.stock | self.bin - raw.location_id
                            ).ids[-1]
                        }
                    ),
                ),
            ]
        if byproduct:
            acts += [
                ("By-products changed", lambda: byproduct[0].write({"cost_share": 41})),
                (
                    "By-products changed",
                    lambda: byproduct[0].write({"location_dest_id": self.bin.id}),
                ),
            ]
        reason, act = dice.choice(acts)
        act()
        return reason

    def test_anything(self):
        paint = self.env["product.attribute"].create(
            {
                "name": "Paint",
                "create_variant": "no_variant",
                "value_ids": [Command.create({"name": n}) for n in ("Red", "Blue")],
            }
        )
        line = self.env["product.template.attribute.line"].create(
            {
                "product_tmpl_id": self.table.product_tmpl_id.id,
                "attribute_id": paint.id,
                "value_ids": [Command.set(paint.value_ids.ids)],
            }
        )
        self.values = line.product_template_value_ids
        kit = self._kit()
        moved = Counter()
        for seed in range(24):
            dice = Random(seed)
            with self.subTest(seed=seed):
                self.warehouse.manufacture_steps = dice.choice(
                    ("mrp_one_step", "pbm", "pbm_sam")
                )
                if not seed % 6:
                    # A kit can be replaced as well.
                    change = self._change(
                        bom_id=kit.id, product_tmpl_id=kit.product_tmpl_id.id
                    )
                    kit = change.new_bom_id
                    kit.bom_line_ids[0].product_qty += 1
                    change.stage_id = self.ready
                    change.action_apply()
                orders = []
                for state in ("draft", "confirmed", "planned"):
                    choices = {
                        "never_product_template_attribute_value_ids": [
                            Command.set(dice.choice(self.values).ids)
                        ]
                    }
                    if dice.random() < 0.3:
                        choices["location_dest_id"] = self.out.id
                    order = self._order(state, dice.choice((1, 5, 6)), **choices)
                    by_hand = dice.random() < 0.3 and self._by_hand(dice, order)
                    orders.append((order, by_hand or True, choices))
                self._next(self._edit(dice))
                for order, answer, choices in orders:
                    self._check(order, answer, **choices)
                    moved[answer is True] += 1
        self.assertGreater(moved[True], 30)
        self.assertGreater(moved[False], 10)
