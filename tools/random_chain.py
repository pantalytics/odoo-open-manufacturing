# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""For `odoo shell`: an order that goes on in backorders until everything is made, with none to four work orders.

Where `random_run.py` knows what every tap does, this only counts at the end, over all orders together: the components of
what was made at each work order are used once, good or failed; so are the lots that were scanned; what comes with it is
booked once; and what was asked is made. The amounts differ at each work order, pieces fail, the office splits what is left,
work orders wait for each other or not, and the wood comes from the shelf, a picking, or an order of its own. On the tablet
Done is undone and done again, work orders are added and moved to another work center, and components and by-products that
were not planned come with it. Some orders have no work orders at all.

    SEEDS=0-99 odoo shell -d DATABASE --no-http <tools/random_chain.py

Needs pan_shop_floor. Nothing is kept.
"""

# ruff: noqa: F821
import os
import random
from collections import Counter

from odoo.exceptions import UserError


class Wrong(Exception):
    pass


class Chain:
    def __init__(self, env, seed):
        self.env, self.seed, self.dice = env, seed, random.Random(seed)
        self.log, self.taps, self.serials = [], 0, 0
        self.scanned = Counter()
        self.want, self.tables = Counter(), 0
        self.added = 0
        self.uses = Counter()
        self.short = False

    def build(self):
        env, dice = self.env, self.dice
        Product = env["product.product"].create
        self.house = env["stock.warehouse"].create(
            {
                "name": f"Chain {self.seed}",
                "code": f"C{self.seed}",
                "manufacture_steps": dice.choice(
                    ["mrp_one_step", "mrp_one_step", "pbm", "pbm_sam"]
                ),
            }
        )
        make = self.house.manu_type_id
        make.reservation_method = dice.choice(["at_confirm", "manual"])
        self.serial = dice.random() < 0.2
        self.wood, self.glue, self.dust, self.table = (
            Product({"name": name, "is_storable": True, "tracking": tracking})
            for name, tracking in (
                ("Wood", "none"),
                ("Glue", "lot"),
                ("Dust", "none"),
                ("Table", "serial" if self.serial else "none"),
            )
        )
        self.lots = env["stock.lot"].create(
            [{"name": f"L{n}", "product_id": self.glue.id} for n in range(3)]
        )
        count = dice.choice([0, 1, 1, 2, 2, 3, 3, 4, 4])
        self.other = env["mrp.workcenter"].create({"name": "Other"})
        centers = env["mrp.workcenter"].create(
            [{"name": f"Center {n}"} for n in range(count)]
        )
        self.apart = count > 2 and dice.random() < 0.35
        bom = env["mrp.bom"].create(
            {
                "product_tmpl_id": self.table.product_tmpl_id.id,
                "consumption": "warning",
                "allow_operation_dependencies": self.apart,
                "operation_ids": [
                    (0, 0, {"name": center.name, "workcenter_id": center.id})
                    for center in centers
                ],
                "bom_line_ids": [
                    (0, 0, {"product_id": self.wood.id, "product_qty": 2}),
                    (0, 0, {"product_id": self.glue.id, "product_qty": 1}),
                ],
                "byproduct_ids": [
                    (0, 0, {"product_id": self.dust.id, "product_qty": 3})
                ],
            }
        )
        self.operations = bom.operation_ids
        if self.apart:
            self.operations[-1].blocked_by_operation_ids = self.operations[:-1]
        self.at = {}
        for line in (*bom.bom_line_ids, *bom.byproduct_ids):
            place = dice.choice([None, *range(count)])
            line.operation_id = self.operations[place] if place is not None else False
            self.at[line.product_id] = line.operation_id.name
        own = dice.random() < 0.25
        if own:
            mto = env.ref("stock.route_warehouse0_mto")
            mto.active = True
            self.wood.route_ids = mto | self.house.manufacture_pull_id.route_id
            env["mrp.bom"].create({"product_tmpl_id": self.wood.product_tmpl_id.id})
        # Enough at both places: what is made again was never picked for it.
        quant = env["stock.quant"]
        places = self.house.lot_stock_id | make.default_location_src_id
        self.stocked = 50 * len(places)
        for place in places:
            quant._update_available_quantity(self.wood, place, 300)
            for lot in self.lots:
                quant._update_available_quantity(self.glue, place, 50, lot_id=lot)
        self.asked = dice.randint(2, 4 if self.serial else 8)
        self.order = env["mrp.production"].create(
            {
                "product_id": self.table.id,
                "bom_id": bom.id,
                "product_qty": self.asked,
                "picking_type_id": make.id,
                "location_src_id": make.default_location_src_id.id,
                "location_dest_id": make.default_location_dest_id.id,
            }
        )
        self.order.action_confirm()
        for child in self.order._get_children():
            child.with_context(skip_redirection=True).button_mark_done()
        for picking in self.order.picking_ids.filtered(
            lambda p: p.state not in ("done", "cancel")
        ):
            if self.wood in picking.move_ids.product_id:
                picking.action_assign()
                picking.move_ids.picked = True
                picking.button_validate()
        self.order.action_assign()
        self.log.append(
            f"{self.house.manufacture_steps}, {make.reservation_method}, own wood {own}, apart {self.apart}, asked {self.asked}, "
            f"serial {self.serial}, { {p.name: name for p, name in self.at.items()} }"
        )

    @property
    def orders(self):
        self.env.invalidate_all()
        return self.order.production_group_id.production_ids or self.order

    def tap(self, workorder, kind, yes=(), **values):
        """Says yes to whatever is asked."""
        yes = list(yes)
        for _turn in range(6):
            self.taps += 1
            op = {"uid": f"chain-{self.seed}-{self.taps}", "kind": kind, "yes": yes}
            whole = workorder._name == "mrp.production"
            op.update(values, workorder=f"mo-{workorder.id}" if whole else workorder.id)
            result = self.env["pan.shop.floor"].run([op])["results"][0]
            self.env.invalidate_all()
            if result["ok"]:
                self.uses[kind] += 1
                return
            keys = [option["key"] for option in result.get("options", [])]
            if not keys or keys[0] in yes:
                break
            yes.append(keys[0])
        raise Wrong(f"{kind} at {workorder.display_name}: {result}")

    def split(self, order):
        """The office makes parts of what is left."""
        dice, qty = self.dice, int(order.product_qty)
        parts = [1] * dice.randint(2, min(qty, 3))
        for _piece in range(qty - len(parts)):
            parts[dice.randrange(len(parts))] += 1
        try:
            with self.env.cr.savepoint():
                order._split_productions({order: parts})
        except UserError:
            # Odoo does not split an order with a work order that was cancelled.
            if "cancel" not in order.workorder_ids.mapped("state"):
                raise
            return
        self.log.append(f"{order.name} split in {parts}")

    def scan(self, workorder, move, made):
        there = Counter()
        for line in move.move_line_ids.filtered("picked"):
            there[line.lot_id] += line.quantity
        need = made * move.unit_factor - sum(there.values())
        while need > 0:
            lot = self.dice.choice(list(self.lots))
            part = self.dice.randint(1, int(need))
            values = {"lot": lot.name, "seen": there[lot], "qty": there[lot] + part}
            self.tap(workorder, "component", move=move.id, **values)
            there[lot] += part
            self.scanned[lot] += part
            need -= part

    def place(self, order, product):
        """The name of the work order where a component is used. When the bill of materials does not say, that is its last
        operation, also when somebody adds a work order after it; without operations it is the first one that was added."""
        names = [w.name for w in order.workorder_ids if not w.operation_id]
        if self.at[product] or self.operations:
            return self.at[product] or self.operations[-1].name
        return min(names, key=lambda name: int(name.split()[1])) if names else None

    def add_workorder(self, order, after):
        self.added += 1
        values = {"name": f"Added {self.added}", "workcenter": self.other.id}
        self.tap(after or order, "add_workorder", after=after.id, **values)
        self.log.append(f"{order.name}: {values['name']} after {after.name}")

    def add_goods(self, work):
        """What was not planned: all of it is in this order."""
        dice, qty = self.dice, self.dice.randint(1, 3)
        product = dice.choice([self.wood, self.glue, self.dust])
        values = {"product": product.id, "qty": qty}
        if product == self.glue:
            lot = dice.choice(list(self.lots))
            values["lot"] = lot.name
            self.scanned[lot] += qty
        kind = "add_byproduct" if product == self.dust else "add_component"
        self.tap(work, kind, **values)
        self.want[product] += qty
        self.log.append(f"{work.display_name}: {qty} {product.name} more")

    def done(self, workorder, good, failed):
        """What has lots is scanned first, and what is made gets its numbers."""
        order = workorder.production_id
        came = workorder.qty_reported_from_previous_wo
        for move in self.env["pan.shop.floor"]._components(workorder):
            if move.product_id == self.glue and not move.additional:
                self.scan(workorder, move, came + good + failed)
        values = {"qty": good, "failed": failed, "seen": 0}
        active = order.workorder_ids.filtered(lambda w: w.state != "cancel")
        if self.serial and workorder == active[-1]:
            for _piece in range(good + failed - len(order.lot_producing_ids)):
                self.number(workorder)
            names = order.lot_producing_ids[:failed].mapped("name")
            values["failed_lots"] = names
        self.tap(workorder, "done", **values)

    def number(self, work):
        self.serials += 1
        self.tap(work, "lot", name=f"C{self.seed}-{self.serials}")

    def work(self, order):
        dice, floor, made = self.dice, self.env["pan.shop.floor"], []
        if dice.random() < 0.15 and not order.workorder_ids:
            self.add_workorder(order, order.workorder_ids)
        if not order.workorder_ids:
            return self.work_whole(order)

        def active():
            order.invalidate_recordset()
            return order.workorder_ids.filtered(lambda w: w.state != "cancel")

        while todo := active().filtered(lambda w: w.state != "done"):
            workorder = todo[0]
            if dice.random() < 0.08:
                # Not where every piece has passed already: that is refused.
                after = made[-1][0] if made and dice.random() < 0.5 else workorder
                there = [w.qty_reported_from_previous_wo for w in after._pan_after()]
                if max(there, default=0) < order.product_qty:
                    self.add_workorder(order, after)
                    continue
            if dice.random() < 0.08:
                self.tap(workorder, "start")
                self.tap(workorder, "move", to=self.other.id)
            if dice.random() < 0.12:
                self.add_goods(workorder)
            asked = int(floor._asked(workorder))
            if asked < 1:
                raise Wrong(f"{workorder.display_name} asks {asked}")
            failed = min(dice.choice([0, 0, 0, 1, 1, 2]), asked - 1)
            good = asked - failed
            if dice.random() < 0.5:
                good = dice.randint(1, good)
            is_last = workorder == active()[-1]
            # One more than came in, where the count before it is not needed any more to know what is left.
            whole = not failed and active() == order.workorder_ids
            if dice.random() < 0.05 and whole and not self.serial:
                good += 1
            if dice.random() < 0.15:
                # A mistake first: less, and taken back.
                less = (good, failed)
                if not (self.serial and is_last):
                    less = dice.randint(1, good), dice.randint(0, failed)
                self.done(workorder, *less)
                self.tap(workorder, "undo_done")
                self.log.append(f"{workorder.display_name}: undone {less}")
            self.done(workorder, good, failed)
            made.append((workorder, good, failed))
            if len(made) > 1 and dice.random() < 0.08:
                for one, _good, _failed in reversed(made[-2:]):
                    self.tap(one, "undo_done")
                for one, *amounts in made[-2:]:
                    self.done(one, *amounts)
                self.log.append(f"{workorder.display_name}: undone with that before it")
            self.log.append(
                f"{workorder.display_name}: asked {asked}, good {good}, failed {failed}, "
                f"there {workorder.qty_reported_from_previous_wo}"
            )
        self.close(order, active()[-1])
        for workorder, good, failed in made:
            for product, each in ((self.wood, 2), (self.glue, 1)):
                if workorder.name == self.place(order, product):
                    self.want[product] += each * (good + failed)
            if workorder.name == self.at[self.dust]:
                self.want[self.dust] += 3 * good
        self.count(made[-1][1])
        return None

    def count(self, tables):
        self.tables += tables
        if not self.at[self.dust]:  # it comes with the product
            self.want[self.dust] += 3 * tables

    def work_whole(self, order):
        """Without work orders: how much was made is said at closing."""
        qty = self.dice.randint(1, int(order.product_qty))
        if self.dice.random() < 0.3:
            self.add_goods(order)
        for move in order.move_raw_ids:
            if move.product_id == self.glue and not move.additional:
                self.scan(order, move, qty)
        for _piece in range(qty if self.serial else 0):
            self.number(order)
        self.close(order, order, qty=qty)
        for product, each in ((self.wood, 2), (self.glue, 1)):
            self.want[product] += each * qty
        self.count(qty)

    def close(self, order, work, **values):
        answer = "no_backorder" if self.dice.random() < 0.04 else "backorder"
        self.short = self.short or answer == "no_backorder"
        self.tap(work, "close", yes=[answer], **values)
        moves = order.move_raw_ids | order.move_byproduct_ids
        self.log.append(
            f"{order.name} closed: {[(m.product_id.name, m.quantity) for m in moves]}"
        )

    def compare(self):
        orders = self.orders
        moves = orders.move_raw_ids | orders.move_finished_ids
        moves = moves.filtered(lambda m: m.state == "done")

        def same(what, got, want):
            if got != want:
                raise Wrong(f"{what}: {got} instead of {want}")

        def booked(product):
            return sum(
                moves.filtered(lambda m: m.product_id == product).mapped("quantity")
            )

        for product in (self.wood, self.glue, self.dust):
            same(product.name, booked(product), self.want[product])
        used = Counter()
        for line in moves.move_line_ids.filtered(lambda x: x.product_id == self.glue):
            used[line.lot_id.name] += line.quantity
        same("lots", used, Counter({k.name: v for k, v in self.scanned.items()}))
        for lot in self.lots:
            quants = self.env["stock.quant"].search(
                [
                    ("lot_id", "=", lot.id),
                    ("location_id", "child_of", self.house.view_location_id.id),
                ]
            )
            left = self.stocked - self.scanned[lot]
            same(f"stock of {lot.name}", sum(quants.mapped("quantity")), left)
        same("tables", booked(self.table), self.tables)
        if self.tables < self.asked and not self.short:
            raise Wrong(f"{self.tables} of {self.asked} made")

    def go(self):
        self.build()
        while todo := self.orders.filtered(lambda o: o.state not in ("done", "cancel")):
            order = todo[0]
            few = order.product_qty < 2 or self.serial
            if order.state == "confirmed" and not few and self.dice.random() < 0.3:
                self.split(order)
                order = self.orders.browse(order.id)
            self.work(order)
        self.compare()
        return len(self.orders)


# Whoever runs this does the work and the office.
env.user.group_ids |= env.ref("mrp.group_mrp_manager")
env.user.group_ids |= env.ref("mrp.group_mrp_byproducts")
first, _dash, last = os.environ.get("SEEDS", "0-9").partition("-")
orders, uses = 0, Counter()
for seed in range(int(first), int(last or first) + 1):
    chain = Chain(env, seed)
    with env.cr.savepoint(flush=True) as point:
        try:
            orders += chain.go()
            uses += chain.uses
        except Exception:
            print(f"seed {seed}", *chain.log, sep="\n  ")
            raise
        point.rollback()
    env.invalidate_all()
env.cr.rollback()
print(dict(uses))
print(
    f"RANDOM CHAIN: seeds {first} to {last or first}, {orders} orders, nothing differs"
)
