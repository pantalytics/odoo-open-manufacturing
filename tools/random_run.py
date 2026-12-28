# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""For `odoo shell`: random taps on the shop floor, against a small model of what has to come out.

Two people, each at a tablet that loses its network now and then: taps wait there and arrive later, in batches; a batch is
sent twice when the answer was lost. The clock is ours. The model says of every tap whether it is taken, asked about or
refused, and in the end what every order made, consumed and scrapped, how long everybody worked, what that cost, and what is
in stock. Components have lots or serial numbers, and so have some products. With pan_shop_floor_quality there are quality
checks, with pan_shop_floor_cost people have an hourly cost that changes now and then.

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
from random_factory import Factory  # noqa: E402
from random_model import Wrong  # noqa: E402

BEGIN = datetime(2026, 3, 2, 6, 0, 0)
ATONCE = 10


class Run(Factory):
    def __init__(self, env, seed, steps):
        self.env, self.seed, self.steps = env, seed, steps
        self.dice = random.Random(seed)
        self.now = BEGIN
        self.number = 0
        self.log, self.taken = [], {}
        self.answers = {}

    # the tablets

    def look(self, tablet, job):
        if job.id not in tablet.seen or not tablet.offline:
            floor = self.env["pan.shop.floor"].with_user(tablet.user)
            tablet.seen[job.id] = shown = floor.workorder(job.id, tablet.operator)
            self.model.show(job, shown["steps"])
        return tablet.seen[job.id]

    def make(self, tablet):
        """A tap somebody could make on what the tablet shows."""
        dice = self.dice
        order = dice.choice([o for o in self.orders if not o.closed] or self.orders)
        ready = [job for job in order.jobs if not job.over]
        # Now and then the wrong one: painted before it was sawn is not tried, that is not what a tablet offers first.
        job = ready[0] if ready and dice.random() < 0.85 else dice.choice(order.jobs)
        if job.place and not order.jobs[0].over:
            job = order.jobs[0]
        if job.gone:
            job = order.jobs[1]
        shown = self.look(tablet, job)
        kinds = ["start"] * 4 + ["pause"] * 3 + ["undo_start", "scrap", "block"]
        kinds += ["component"] * 5 + ["done"] * 3 + ["unblock"] * 2
        kinds += ["close"] * (20 if not ready else 0)
        kinds += ["lot"] * (6 if order.serial else 0)
        kinds += ["step"] * (12 if job.checks else 0) + ["again"] * bool(job.checks)
        kinds += ["add_component"]
        kind = dice.choice(kinds)
        if order.jobs[0].done and dice.random() < 0.1:
            kind, job = (
                "undo_done",
                dice.choice([one for one in order.jobs if not one.gone]),
            )
        if self.model.blocked and dice.random() < 0.3:
            kind = "unblock"
            job = order.jobs[min(self.model.blocked)]
            if job.gone:
                return None
        op = {"kind": kind, "workorder": job.id}
        parts = [
            one for one in shown["components"] if one["id"] in order.moves.values()
        ]
        if kind == "add_component":
            op.update(product=self.wood.id, qty=dice.randint(1, 3))
        if kind in ("component", "scrap"):
            if not parts:
                return None
            part = dice.choice(parts)
            lot = dice.choice(self.lots.mapped("name"))
            has_lots = part["tracking"] != "none"
            numbers = part["tracking"] == "serial"
            if kind == "scrap":
                most = 1 if numbers and dice.random() < 0.8 else 3
                op.update(product=part["product_id"], qty=dice.randint(1, most))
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
                if numbers:
                    op["qty"] = dice.choice([1] * 8 + [0, 2])
        elif kind == "done":
            asked = max(int(shown["qty"]), 0)
            failed = dice.choice([0, 0, 0, dice.randint(1, 2)])
            made = dice.choice([asked, asked, dice.randint(0, asked + 1)])
            there = shown["lots"]
            if order.serial and job.place and dice.random() < 0.8:
                made = len(there)
            op.update(qty=max(made - failed, 0), seen=shown["made"])
            if failed:
                op.update(failed=failed, failed_to="scrap")
                if there and dice.random() < 0.8:
                    op["failed_lots"] = dice.sample(there, min(failed, len(there)))
        elif kind == "lot":
            if dice.random() < 0.3:
                op["generate"] = True
            elif shown["lots"] and dice.random() < 0.3:
                op.update(name=dice.choice(shown["lots"]), remove=True)
            else:
                op["name"] = f"S{dice.randint(1, 12)}"
        elif kind in ("step", "again"):
            step = dice.choice(shown["steps"])
            op["step"] = step["id"]
            if kind == "step" and step["type"] == "measure":
                op["measure"] = dice.choice([9, 10, 11, 10.5, 12, 8.9])
            elif kind == "step":
                op["result"] = dice.choice(["pass", "pass", "pass", "fail"])
        elif kind == "block":
            op["reason"] = self.reason
        elif kind == "pause" and dice.random() < 0.3:
            others = [one for one in shown["running"] if not one["mine"]]
            if others:
                op["whose"] = {
                    "user": others[0]["user"],
                    "employee": others[0]["employee"],
                    "person": others[0]["employee" if self.badges else "user"],
                }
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
            for order in [order for order in self.orders if order.rest]:
                self.make_rest(order)
            self.read(answer["workorders"])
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

    def read(self, workorders):
        """What only the server knows: the numbers it gave its checks, and those it made up."""
        for shown in workorders:
            job = self.model.jobs[shown["id"]]
            self.model.show(job, shown["steps"])
            serials = job.order.serials
            new = [name for name in shown["lots"] if name not in serials]
            if None in serials and serials.count(None) == len(new):
                known = [name for name in serials if name]
                job.order.serials = known + new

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
            """SELECT p.id, l.stock_lot_id FROM mrp_production p JOIN mrp_production_stock_lot_rel l
                ON l.mrp_production_id = p.id WHERE p.id IN %s ORDER BY 1, 2""",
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
            product = getattr(self, name, self.glue)
            lot = self.lots.filtered(lambda one, name=name: one.name == name)
            quants = self.env["stock.quant"].search(
                [
                    ("location_id", "=", self.stock.id),
                    ("product_id", "=", product.id),
                    *([("lot_id", "=", lot.id)] if lot else []),
                ]
            )
            same(f"stock of {name}", sum(quants.mapped("quantity")), want)
        if self.with_books:
            self.compare_books(same)
        for tablet in self.tablets:
            floor = self.env["pan.shop.floor"].with_user(tablet.user)
            mine = {card["id"] for card in floor.home(tablet.operator)["mine"]}
            same(f"My Work of {tablet.person}", mine, self.model.mine(tablet.person))
        for order in self.orders:
            if order.closed and not order.cancelled and order.labour is None:
                self.read_assumed(order, same)
        for order in self.orders:
            record = self.env["mrp.production"].browse(order.id)
            ended = "cancel" if order.cancelled else "done"
            same(f"{order.name} closed", record.state == ended, order.closed)
            for job in order.jobs:
                self.compare_job(order, job, same)
            numbers = record.lot_producing_ids.mapped("name") if order.serial else []
            same(f"{order.name} numbers", sorted(numbers), sorted(order.serials))
            if self.with_cost:
                self.compare_cost(order, record, same)
            if order.cancelled:
                continue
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

    def read_assumed(self, order, same):
        """When Odoo says the time was that nobody booked, and of whom. It is never of who closed the order."""
        for job in order.jobs:
            if not job.assumed:
                continue
            lines = self.env["mrp.workorder"].browse(job.id).time_ids
            lines = lines.filtered(lambda t: t.date_end > t.date_start)
            what = f"{order.name} at {job.place} assumed"
            same(what, bool(lines), True)
            record = self.env["mrp.workorder"].browse(job.id)
            seconds = sum((t.date_end - t.date_start).total_seconds() for t in lines)
            same(
                f"{what} minutes",
                abs(seconds / 60 - record.duration_expected) < 0.1,
                True,
            )
            sole = self.employees[job.sole].ids if job.sole else []
            same(f"{what} of", lines.pan_employee_id.ids, sole)
            self.model.book(job, [(t.date_start, t.date_end) for t in lines])
        order.labour = self.model.close_labour(order)

    def compare_job(self, order, job, same):
        what = f"{order.name} at {job.place}"
        record = self.env["mrp.workorder"].browse(job.id)
        same(f"{what} done", record.state == "done", job.done)
        if job.gone or job.order.cancelled:
            same(f"{what} has nothing to do", record.state == "cancel", not job.done)
        if job.done:
            same(f"{what} made", record.qty_produced, job.made)
            same(f"{what} failed", record.pan_qty_failed, job.failed)
        checks = job.checks.items()
        if checks:
            steps = {
                step["title"]: step["state"]
                for step in self.env["pan.shop.floor"]._steps(record)
                if step["title"]
                in job.titles  # of the next one too, once that is cancelled
            }
            wanted = {title: check["state"] for title, check in checks}
            same(f"{what} checks", steps, wanted)
        rows = {}
        for time in record.time_ids:
            person = time.pan_employee_id.id if self.badges else time.user_id.id
            rows.setdefault(person, []).append((time.date_start, time.date_end or None))
        if job.assumed:
            rows.pop(False, None)  # of nobody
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

    def compare_cost(self, order, record, same):
        """Of every work order what people cost, and of what was made the value: the wood, the machines and the people."""

        def near(what, got, want):
            if abs(got - want) > 0.02:
                same(what, got, want)

        for job, workorder in zip(order.jobs, record.workorder_ids, strict=True):
            want = self.model.labour(job, self.now)
            near(
                f"{record.name} at {job.place} people", workorder._pan_labour()[1], want
            )
        if order.closed and not order.cancelled:
            hours = [
                workorder.duration_expected / 60
                if job.assumed
                else order.machine_hours[job.place]
                for job, workorder in zip(order.jobs, record.workorder_ids, strict=True)
            ]
            machines = sum(
                h * c.costs_hour for h, c in zip(hours, self.centers, strict=True)
            )
            made = record.move_finished_ids.filtered(
                lambda m: m.state == "done" and m.product_id == record.product_id
            )
            wood = order.wood + sum(order.more.values())
            value = wood + machines + order.labour
            near(f"{record.name} value", sum(made.mapped("value")), value)

    def compare_books(self, same):
        """Every entry balances. What went into work in progress came out of it: a cent at most for every hour that was
        rounded."""
        entries = self.env["account.move"].search([("id", ">", self.first_entry)])
        for entry in entries:
            total = sum(entry.line_ids.mapped("balance"))
            same(f"{entry.ref} balance", round(total, 6), 0)
            same(f"{entry.ref} state", entry.state, "posted")
        lines = entries.line_ids.filtered(lambda x: x.account_id == self.progress)
        closed = sum(order.closed and not order.cancelled for order in self.orders)
        same("work in progress is used", bool(lines), bool(closed))
        left = sum(lines.mapped("balance"))
        if abs(left) > 0.02 * closed:
            same("work in progress", left, 0)

    def note(self, person, kind, what):
        op = {"kind": kind, "at": self.now}
        self.log.append((self.now - BEGIN, person, op, "ok", what))

    def office(self):
        """A planner cancels an order, or puts a time right."""
        waits = {op["workorder"] for tablet in self.tablets for op in tablet.queue}
        order = self.dice.choice(self.orders)
        record = self.env["mrp.production"].browse(order.id)
        if self.dice.random() < 0.3:
            if not order.closed and not waits & {job.id for job in order.jobs}:
                record.action_cancel()
                self.model.cancel(order, self.now)
                self.env.invalidate_all()
                self.note(0, "cancel", order.name)
            return
        for job in order.jobs:
            for person, times in job.times.items():
                rows = record.workorder_ids[job.place].time_ids.filtered(
                    lambda t, p=person: (
                        (t.pan_employee_id.id if self.badges else t.user_id.id) == p
                    )
                )
                if job.assumed or len(rows) != 1 or len(times) != 1 or not times[0][1]:
                    continue
                start, end = times[0]
                times[0][1] = start + timedelta(
                    seconds=(end - start).total_seconds() // 2
                )
                rows.date_end = times[0][1]
                self.env.invalidate_all()
                self.note(person, "correct", job.id)
                return

    def go(self):
        with freeze_time(self.now) as clock:
            self.build()
            try:
                for _step in range(self.steps):
                    self.now += timedelta(
                        seconds=self.dice.choice([0, 1, 5, 40, 90, 300, 1200])
                    )
                    clock.move_to(self.now)
                    if self.with_cost and self.dice.random() < 0.05:
                        self.raise_cost(self.dice.choice(self.tablets).person)
                    if self.dice.random() < 0.06:
                        self.office()
                    if all(order.closed for order in self.orders):
                        break
                    if self.now - BEGIN > timedelta(hours=20):
                        break  # who signed in has to do it again after a day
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
