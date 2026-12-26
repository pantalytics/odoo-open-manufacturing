# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""For `odoo shell`: random taps on the shop floor, against a small model of what has to come out.

Two people, each at a tablet that loses its network now and then: taps wait there and arrive later, in batches; a batch is
sent twice when the answer was lost. The clock is ours. The model says of every tap whether it is taken, asked about or
refused, and in the end what every order made, consumed and scrapped, how long everybody worked, and what is in stock.

    SEEDS=0-9 STEPS=60 odoo shell -d DATABASE --no-http <tools/random_run.py

From the root of this repository, or with TOOLS as the path of this folder. Needs pan_shop_floor. Nothing is kept. The first seed that differs is printed with its taps, and the run fails.
"""

# ruff: noqa: F821
import os
import random
import sys
from datetime import datetime, timedelta

from freezegun import freeze_time

sys.path.insert(0, os.environ.get("TOOLS", "tools"))
from random_model import Model, Order, Wrong  # noqa: E402

BEGIN = datetime(2026, 3, 2, 6, 0, 0)
ATONCE = 10


class Tablet:
    """One person at a tablet: what it showed last, and what waits to be sent."""

    def __init__(self, person, user, operator=None):
        self.person, self.user, self.operator = person, user, operator
        self.queue, self.seen, self.offline = [], {}, False


class Run:
    def __init__(self, env, seed, steps):
        self.env, self.seed, self.steps = env, seed, steps
        self.dice = random.Random(seed)
        self.now = BEGIN
        self.number = 0
        self.log, self.taken = [], {}
        self.answers = {}

    # the factory

    def build(self):
        env, dice = self.env, self.dice
        self.house = env["stock.warehouse"].search(
            [("company_id", "=", env.company.id)], limit=1
        )
        self.stock = self.house.lot_stock_id
        # Seeds in turn: a login each, or badges at one login.
        env.company.pan_shop_floor_sign_in = badges = self.seed % 2 == 1
        users = env["res.users"]
        for name in ("Ann", "Bob"):
            users |= users.create(
                {
                    "name": name,
                    "login": f"random-{name}",
                    "group_ids": [(4, env.ref("mrp.group_mrp_user").id)],
                }
            )
        self.tablets = [Tablet(user.id, user) for user in users]
        if badges:
            self.tablets = []
            for name in ("Ann", "Bob"):
                employee = env["hr.employee"].create(
                    {"name": name, "barcode": f"RANDOM{name}"}
                )
                floor = env["pan.shop.floor"].with_user(users[0])
                key = floor.sign_in(employee.barcode)["pass"]
                self.tablets.append(Tablet(employee.id, users[0], key))
        self.badges = badges
        centers = env["mrp.workcenter"].create([{"name": "Saw"}, {"name": "Paint"}])
        self.reason = env["pan.shop.floor"].reasons()[0]["id"]
        Product = env["product.product"].create
        self.wood = Product({"name": "Wood", "is_storable": True})
        self.glue = Product({"name": "Glue", "is_storable": True, "tracking": "lot"})
        self.lots = env["stock.lot"].create(
            [{"name": f"G{n}", "product_id": self.glue.id} for n in range(3)]
        )
        stock = {"wood": 200, "table": 0}
        env["stock.quant"]._update_available_quantity(self.wood, self.stock, 200)
        for lot in self.lots:
            stock[lot.name] = dice.randint(3, 12)
            env["stock.quant"]._update_available_quantity(
                self.glue, self.stock, stock[lot.name], lot_id=lot
            )
        self.model = Model(stock)
        self.table = Product({"name": "Table", "is_storable": True})
        self.orders = []
        for _n in range(dice.randint(2, 4)):
            # None: the bill of materials does not say at which operation, as Odoo makes it.
            wood_at, glue_at = dice.choice([0, 1, None]), dice.choice([0, 1, None])
            bom = env["mrp.bom"].create(
                {
                    "product_tmpl_id": self.table.product_tmpl_id.id,
                    "consumption": "warning",
                    "operation_ids": [
                        (0, 0, {"name": center.name, "workcenter_id": center.id})
                        for center in centers
                    ],
                    "bom_line_ids": [
                        (0, 0, {"product_id": self.wood.id, "product_qty": 2}),
                        (0, 0, {"product_id": self.glue.id, "product_qty": 1}),
                    ],
                }
            )
            for line, place in zip(bom.bom_line_ids, (wood_at, glue_at), strict=True):
                line.operation_id = (
                    bom.operation_ids[place] if place is not None else False
                )
            record = env["mrp.production"].create(
                {
                    "product_id": self.table.id,
                    "bom_id": bom.id,
                    "product_qty": dice.randint(1, 6),
                }
            )
            record.action_confirm()
            record.action_assign()
            order = Order(record, wood_at, glue_at)
            self.orders.append(order)
            self.model.add(order)

    # the tablets

    def look(self, tablet, job):
        if job.id not in tablet.seen or not tablet.offline:
            floor = self.env["pan.shop.floor"].with_user(tablet.user)
            tablet.seen[job.id] = floor.workorder(job.id, tablet.operator)
        return tablet.seen[job.id]

    def make(self, tablet):
        """A tap somebody could make on what the tablet shows."""
        dice = self.dice
        order = dice.choice([o for o in self.orders if not o.closed] or self.orders)
        ready = [job for job in order.jobs if not job.done]
        # Now and then the wrong one: painted before it was sawn is not tried, that is not what a tablet offers first.
        job = ready[0] if ready and dice.random() < 0.85 else dice.choice(order.jobs)
        if job.place and not order.jobs[0].done:
            job = order.jobs[0]
        shown = self.look(tablet, job)
        kinds = ["start"] * 4 + ["pause"] * 3 + ["undo_start", "scrap", "block"]
        kinds += ["component"] * 5 + ["done"] * 3 + ["unblock"] * 2
        kinds += ["close"] * (20 if not ready else 0)
        kind = dice.choice(kinds)
        if self.model.blocked and dice.random() < 0.3:
            kind = "unblock"
            job = order.jobs[min(self.model.blocked)]
        op = {"kind": kind, "workorder": job.id}
        parts = shown["components"]
        if kind in ("component", "scrap"):
            if not parts:
                return None
            part = dice.choice(parts)
            lot = dice.choice(self.lots.mapped("name"))
            has_lots = part["tracking"] == "lot"
            if kind == "scrap":
                op.update(product=part["product_id"], qty=dice.randint(1, 3))
                if has_lots:
                    op["lot"] = lot
            else:
                waits = [
                    w["qty"]
                    for w in tablet.queue
                    if w["kind"] == "component"
                    and w["move"] == part["id"]
                    and (not has_lots or w["lot"] == lot)
                ]
                seen = part["used"]
                if has_lots:
                    seen = sum(
                        x["qty"]
                        for x in part["lots"]
                        if x["name"] == lot and x["picked"]
                    )
                    op["lot"] = lot
                need = int(part["needed"])
                op.update(
                    move=part["id"],
                    seen=waits[-1] if waits else seen,
                    qty=dice.choice([need, need, need, dice.randint(0, need + 2)]),
                )
        elif kind == "done":
            asked = max(int(shown["qty"]), 0)
            failed = dice.choice([0, 0, 0, dice.randint(1, 2)])
            made = dice.choice([asked, asked, dice.randint(0, asked + 1)])
            op.update(qty=max(made - failed, 0), seen=shown["made"])
            if failed:
                op.update(failed=failed, failed_to="scrap")
        elif kind == "block":
            op["reason"] = self.reason
        self.number += 1
        op.update(uid=f"random-{self.seed}-{self.number}", operator=tablet.operator)
        op["at"] = self.now
        return op

    def send(self, tablet):
        """What waits goes out in order. An answer that got lost: the same taps again, and nothing changes."""
        while tablet.queue:
            batch = tablet.queue[:ATONCE]
            tablet.queue = tablet.queue[ATONCE:]
            ops = [
                {
                    **{k: v for k, v in op.items() if k != "at"},
                    "age": (self.now - op["at"]).total_seconds(),
                }
                for op in batch
            ]
            floor = self.env["pan.shop.floor"].with_user(tablet.user)
            wanted = [
                self.model.take(op, tablet.person, op["at"], self.now) for op in batch
            ]
            answer = floor.run(ops)
            self.env.invalidate_all()
            for op, want, result in zip(batch, wanted, answer["results"], strict=True):
                got = "ok" if result["ok"] else result["code"]
                self.log.append((self.now - BEGIN, tablet.person, op, got, result))
                if got != want:
                    raise Wrong(f"{op['kind']}: {got} instead of {want}")
            if self.dice.random() < 0.3:
                before = self.state()
                again = floor.run(ops)["results"]
                self.env.invalidate_all()
                if [r["ok"] for r in again] != [r["ok"] for r in answer["results"]]:
                    raise Wrong("sent again: another answer")
                if self.state() != before:
                    raise Wrong("sent again: booked twice")
            for order in answer["workorders"]:
                tablet.seen[order["id"]] = order
            for op, result in zip(batch, answer["results"], strict=True):
                if not result["ok"] and result["code"] == "ask":
                    self.reply(tablet, op, result)

    def reply(self, tablet, op, result):
        keys = [option["key"] for option in result["options"]]
        if "stock" in keys or self.dice.random() < 0.15:
            return  # no
        self.number += 1
        yes = [*op.get("yes", []), self.dice.choice(keys)]
        uid = f"random-{self.seed}-{self.number}"
        tablet.queue.append({**op, "yes": yes, "uid": uid})

    # looking

    def state(self):
        """All that is booked, of the database itself."""
        self.env.flush_all()
        ids = tuple(order.id for order in self.orders)
        found = []
        for query in (
            "SELECT id, state, qty_produced, pan_qty_failed FROM mrp_workorder WHERE production_id IN %s ORDER BY id",
            """SELECT t.id, t.date_start, t.date_end FROM mrp_workcenter_productivity t
                JOIN mrp_workorder w ON w.id = t.workorder_id WHERE w.production_id IN %s ORDER BY t.id""",
            """SELECT l.id, l.quantity, l.picked, l.lot_id FROM stock_move_line l JOIN stock_move m ON m.id = l.move_id
                WHERE m.raw_material_production_id IN %s ORDER BY l.id""",
            "SELECT id, scrap_qty FROM stock_scrap WHERE production_id IN %s ORDER BY id",
        ):
            self.env.cr.execute(query, [ids])
            found.append(self.env.cr.fetchall())
        return found

    def compare(self):
        def same(what, got, want):
            if got != want:
                raise Wrong(f"{what}: {got} instead of {want}")

        for name, want in self.model.stock.items():
            product = {"wood": self.wood, "table": self.table}.get(name, self.glue)
            lot = self.lots.filtered(lambda one, name=name: one.name == name)
            quants = self.env["stock.quant"].search(
                [
                    ("location_id", "=", self.stock.id),
                    ("product_id", "=", product.id),
                    *([("lot_id", "=", lot.id)] if lot else []),
                ]
            )
            same(f"stock of {name}", sum(quants.mapped("quantity")), want)
        for order in self.orders:
            record = self.env["mrp.production"].browse(order.id)
            same(f"{order.name} closed", record.state == "done", order.closed)
            for job in order.jobs:
                self.compare_job(order, job, same)
            if order.wood is not None:
                wood = self.env["stock.move"].browse(order.moves["wood"])
                same(f"{order.name} wood", wood.quantity, order.wood)
            glue = {}
            for line in record.move_raw_ids.move_line_ids:
                if line.lot_id and line.picked:
                    name = line.lot_id.name
                    glue[name] = glue.get(name, 0) + line.quantity
            want = {lot: amount for lot, amount in order.glue.items() if amount}
            same(f"{order.name} glue", {k: v for k, v in glue.items() if v}, want)

    def compare_job(self, order, job, same):
        what = f"{order.name} at {job.place}"
        record = self.env["mrp.workorder"].browse(job.id)
        same(f"{what} done", record.state == "done", job.done)
        if job.done:
            same(f"{what} made", record.qty_produced, job.made)
            same(f"{what} failed", record.pan_qty_failed, job.failed)
        rows = {}
        for time in record.time_ids:
            person = time.pan_employee_id.id if self.badges else time.user_id.id
            rows.setdefault(person, []).append((time.date_start, time.date_end or None))
        if job.assumed:
            # Of a login that is nobody's work, and never of the employee who closed the order.
            same(
                f"{what} assumed", bool(rows.pop(False, None)) or not self.badges, True
            )
            if not self.badges:
                return
        for person in {*rows, *job.times}:
            for wanted, got in ((job.times.get(person, []), rows.get(person, [])),):
                same(
                    f"{what} time runs of {person}",
                    sum(end is None for _start, end in got),
                    sum(end is None for _start, end in wanted),
                )
                worked = [
                    sum((end - start).total_seconds() for start, end in some if end)
                    for some in (got, wanted)
                ]
                same(f"{what} seconds of {person}", *worked)
                ends = sorted((start, end or self.now) for start, end in got)
                if any(a[1] > b[0] for a, b in zip(ends, ends[1:], strict=False)):
                    raise Wrong(f"{what}: a minute counts twice for {person}")

    def go(self):
        with freeze_time(self.now) as clock:
            self.build()
            try:
                for _step in range(self.steps):
                    self.now += timedelta(
                        seconds=self.dice.choice([0, 1, 5, 40, 90, 300, 1200])
                    )
                    clock.move_to(self.now)
                    if all(order.closed for order in self.orders):
                        break
                    tablet = self.dice.choice(self.tablets)
                    op = self.make(tablet)
                    if op:
                        tablet.queue.append(op)
                    if self.dice.random() < 0.15:
                        tablet.offline = not tablet.offline
                    if not tablet.offline:
                        self.send(tablet)
                        self.compare()
                for tablet in self.tablets:
                    tablet.offline = False
                    self.send(tablet)
                self.compare()
            except Exception:
                print(
                    f"seed {self.seed}, badges {self.badges}, blocked {self.model.blocked}"
                )
                for order in self.orders:
                    print(
                        " ", order.name, order.qty, order.at, [j.id for j in order.jobs]
                    )
                for moment, person, op, _got, result in self.log[-25:]:
                    late = int((moment + BEGIN - op["at"]).total_seconds())
                    said = {
                        k: v
                        for k, v in op.items()
                        if k not in ("uid", "operator", "at")
                    }
                    print(
                        f"  {moment} person {person} {late} s late {said} -> {result}"
                    )
                raise
        return len(self.log), sum(order.closed for order in self.orders)


first, _dash, last = os.environ.get("SEEDS", "0-3").partition("-")
steps = int(os.environ.get("STEPS", "40"))
taps = closed = 0
for seed in range(int(first), int(last or first) + 1):
    with env.cr.savepoint(flush=True) as point:
        done = Run(env, seed, steps).go()
        taps, closed = taps + done[0], closed + done[1]
        env.flush_all()
        point.rollback()
    env.invalidate_all()
    print(f"seed {seed}: {done[0]} taps, {done[1]} closed", flush=True)
env.cr.rollback()
print(
    f"RANDOM RUN: seeds {first} to {last or first}, {taps} taps, {closed} orders closed, nothing differs"
)
