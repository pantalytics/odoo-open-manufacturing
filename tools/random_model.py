# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""The small model of `random_run.py`: what has to come out of a tap. It knows nothing of how the modules do it."""

from datetime import timedelta

from random_extra import Extra

LATE, UNDO = 60, 120


class Wrong(Exception):
    pass


class Job:
    """A work order as it should be."""

    def __init__(self, order, place, record):
        self.order, self.place, self.id = order, place, record.id
        self.done = False
        self.done_at = None  # when that was tapped
        self.made = self.failed = 0
        self.before = 0  # made here in the order this one is a backorder of
        self.gone = False  # all of them were: there is nothing to do here
        self.asked = set()  # who is assigned
        self.times = {}  # person: [[start, end or None]]
        self.checks = {}  # title: how it is answered, and the how manieth it is
        self.sole = None
        self.assumed = False  # nobody timed it: Odoo books the expected time when the order is closed

    @property
    def out(self):
        """How many good ones came out of it."""
        return self.before + self.made

    @property
    def over(self):
        return self.done or self.gone

    def open_time(self, person):
        return next((t for t in self.times.get(person, []) if t[1] is None), None)


class Order:
    """A manufacturing order as it should be: wood without lots, 2 a piece; glue with lots or serial numbers, 1 a
    piece. What is made can have serial numbers, and can leave dust: 1 a piece."""

    def __init__(self, record, wood_at, glue_at, made="table", dust_at=None):
        self.id, self.name, self.qty = record.id, record.name, int(record.product_qty)
        self.at = {"wood": wood_at, "glue": glue_at, "dust": dust_at}
        self.has_dust = bool(record.move_byproduct_ids)
        self.rest = None  # what goes on in a backorder
        self.cancelled = False
        self.made, self.serial = made, made == "clock"
        self.serials, self.failed_serials = [], []
        self.jobs = [Job(self, n, w) for n, w in enumerate(record.workorder_ids)]
        moves = record.move_raw_ids
        self.moves = {
            "wood": moves.filtered(lambda m: m.has_tracking == "none").id,
            "glue": moves.filtered(lambda m: m.has_tracking != "none").id,
        }
        self.wood = None  # as somebody set it, or Done did
        self.wood_before = None  # as somebody set it before that Done
        self.more = {}  # job: wood that was added there
        self.glue = {}  # lot: amount scanned
        self.closed = False
        self.rates = None  # what people cost when it was closed
        self.labour = None

    def job_of(self, component):
        """Where it is consumed: at the last one when the bill of materials does not say, or nothing is done there."""
        job = self.jobs[1 if self.at[component] is None else self.at[component]]
        return self.jobs[1] if job.gone else job


class Model(Extra):
    """What has to happen."""

    def __init__(self, stock, rates, serial_glue=False):
        self.stock, self.rates = dict(stock), rates
        self.serial_glue = serial_glue
        self.steps = {}  # by the number of the server
        self.blocked = set()
        self.jobs = {}

    def add(self, order):
        self.jobs.update({job.id: job for job in order.jobs})

    def elsewhere(self, person, job):
        return [j for j in self.jobs.values() if j is not job and j.open_time(person)]

    def take(self, op, person, at, now):
        """The answer to a tap that was made at `at` and arrives `now`: "ok", or why not."""
        job = self.jobs[op["workorder"]]
        return getattr(self, "on_" + op["kind"])(job, job.order, op, person, at, now)

    def closed(self, job, blocked=True):
        if job.done or job.order.closed:
            return "closed"
        return "blocked" if blocked and job.place in self.blocked else None

    # time

    def on_start(self, job, order, op, person, at, now):
        if why := self.closed(job):
            return why
        if job.open_time(person):
            return "ok"
        yes = op.get("yes", [])
        others = self.elsewhere(person, job)
        if others and not yes and (now - at).total_seconds() < LATE:
            return "ask"
        if "pause_other" in yes:
            for other in others:
                self.stop(other, at, now, person, only=person)
        ends = [end for _start, end in job.times.get(person, [])]
        job.times.setdefault(person, []).append([max([at, *ends]), None])
        return "ok"

    def on_undo_start(self, job, order, op, person, at, now):
        if why := self.closed(job, blocked=False):
            return why
        time = job.open_time(person)
        if time and time[0] < at - timedelta(seconds=UNDO):
            return "late"
        if time:
            job.times[person].remove(time)
        return "ok"

    def on_pause(self, job, order, op, person, at, now):
        if "whose" in op:
            colleague = op["whose"]["person"]
            if job.open_time(colleague):
                self.stop(job, at, now, person, only=colleague)
            return "ok"
        if job.open_time(person):
            self.stop(job, at, now, person, only=person)
            return "ok"
        if (now - at).total_seconds() >= 1 and not order.closed:
            # Somebody else ended it, after this tap was made.
            for time in job.times.get(person, []):
                if time[0] < at < time[1]:
                    time[1] = at
            return "ok"
        return self.closed(job, blocked=False) or "ok"

    def stop(self, job, at, now, by, only=None):
        for person in list(job.times):
            time = job.open_time(person)
            if not time or (only and person != only):
                continue
            if time[0] < at:
                time[1] = at
            else:  # started after that: a colleague worked on until it arrived
                time[1] = time[0] if person == by else now

    def on_block(self, job, order, op, person, at, now):
        if job.place not in self.blocked:
            self.blocked.add(job.place)
            for other in self.jobs.values():
                if other.place == job.place:
                    self.stop(other, at, now, person)
        return "ok"

    def on_unblock(self, job, order, op, person, at, now):
        self.blocked.discard(job.place)
        return "ok"

    # goods

    def left(self, order, lot):
        """Of a lot, besides what is in the other orders already."""
        others = {one.order for one in self.jobs.values()} - {order}
        there = self.stock[lot]
        there -= sum(o.glue.get(lot, 0) for o in others if not o.closed)
        return max(there, 0)

    def used_wood(self, order):
        if order.wood is not None:
            return order.wood
        first = order.jobs[0]
        return 2 * (min(first.out, order.qty) if first.done else order.qty)

    def on_component(self, job, order, op, person, at, now):
        if order.closed:
            return "closed"
        if not job.done and job.place in self.blocked:
            return "blocked"
        if op["move"] == order.moves["wood"]:
            if op["seen"] != self.used_wood(order):
                return "changed"
            order.wood = op["qty"]
            return "ok"
        lot = op["lot"]
        if op["seen"] != order.glue.get(lot, 0):
            return "changed"
        if self.serial_glue and op["qty"] > 1:
            return "number"
        if op["qty"] > self.left(order, lot):
            return "ask"
        order.glue[lot] = op["qty"]
        if not op["qty"]:
            del order.glue[lot]  # scanned again it is the last one
        return "ok"

    def on_scrap(self, job, order, op, person, at, now):
        what = op.get("lot") or "wood"
        used = sum(order.glue.values())
        if not op.get("lot"):
            used = (order.job_of("wood") is job and order.wood) or 0
            used += order.more.get(job, 0)
        if order.closed and not used:
            return "gone"  # the order was closed without it
        if op.get("lot") and self.serial_glue and op["qty"] != 1:
            return "number"
        if op["qty"] > self.stock[what]:
            return "stock"
        self.stock[what] -= op["qty"]
        if op.get("lot") and not order.closed and order.glue.get(what, 0):
            order.glue[what] = min(order.glue[what], self.left(order, what))
        return "ok"

    def on_done(self, job, order, op, person, at, now):
        if why := self.closed(job):
            return why
        made, failed, yes = op["qty"], op.get("failed", 0), op.get("yes", [])
        if any(check["state"] != "pass" for check in job.checks.values()):
            return "steps"
        bad = [name for name in op.get("failed_lots", []) if name in order.serials]
        if bad and len(bad) != failed:
            return "lot"
        if op["seen"]:  # the screen of before somebody undid it
            return "changed"
        first = order.jobs[0]
        asked = order.qty - job.before
        if job.place and first.done:
            asked = min(asked, first.out)
        if made + failed > asked and "more" not in yes:
            return "ask"
        if not made:
            return "number"
        other = order.jobs[1 - job.place]
        out = made if job.place else other.made
        # Asked at whichever of the two is done last.
        if order.serial and other.over and len(order.serials) - len(bad) != out:
            return "lot"
        glue_here = order.job_of("glue") is job
        if glue_here and "less" not in yes:
            if sum(order.glue.values()) < job.before + made + failed:
                return "ask"
        order.serials = [name for name in order.serials if name not in bad]
        order.failed_serials += bad
        job.done, job.made, job.failed = True, made, failed
        job.done_at = at
        job.bad = bad
        if order.job_of("wood") is job:
            order.wood_before = order.wood
        if order.job_of("wood") is job and order.wood is None:
            order.wood = 2 * (job.before + made + failed)
        self.stop(job, at, now, person)
        return "ok"

    def on_undo_done(self, job, order, op, person, at, now):
        if order.closed:
            return "closed"
        if not job.done:
            return "changed"
        if not job.place and order.jobs[1].done:
            return "later"
        if job.done_at > at + timedelta(seconds=10):
            return "later"  # not the Done this tap was about
        if order.job_of("wood") is job and order.wood_before is None:
            if order.wood == 2 * (job.out + job.failed):
                order.wood = None  # nobody put it right
        order.serials += job.bad
        order.failed_serials = [n for n in order.failed_serials if n not in job.bad]
        job.done, job.made, job.failed = False, 0, 0
        return "ok"

    def on_add_component(self, job, order, op, person, at, now):
        if order.closed:
            return "closed"
        order.more[job] = order.more.get(job, 0) + op["qty"]
        return "ok"

    def on_close(self, job, order, op, person, at, now):
        if order.closed:
            return "closed"
        if not all(one.over for one in order.jobs):
            return "steps"
        checks = [check for one in order.jobs for check in one.checks.values()]
        if any(check["state"] != "pass" for check in checks):
            return "steps"
        if order.serial and len(order.serials) != order.jobs[1].made:
            return "lot"
        yes = op.get("yes", [])
        made, last = order.jobs[1].made, order.jobs[1]
        halfway, wood_on, glue_on = self.halfway(order)
        if (
            wood_on or glue_on or (halfway and order.has_dust and order.at["dust"] == 0)
        ) and (not {"backorder", "no_backorder"} & set(yes)):
            return "ask"
        if "backorder" not in yes:
            wood_on, glue_on = 0, {}
        wood = order.wood - wood_on
        first, left = order.jobs[0], 0
        if first.gone and "no_backorder" in yes:
            left = halfway  # came in from the order before, and ends here
            if order.at["wood"] == 0 and wood == 2 * (made + last.failed):
                wood += 2 * left
        glue = sum(order.glue.values()) - sum(glue_on.values())
        more = sum(order.more.values())
        differs = wood + more != 2 * made or glue != made
        # More only because some failed was said at Done.
        failed = {
            what: sum(j.failed for j in order.jobs[order.job_of(what).place :])
            for what in ("wood", "glue")
        }
        right = {what: made + failed[what] for what in failed}
        why = any(failed.values()) and all(
            used == each * made or (used == each * right[what] and not added)
            for what, used, each, added in (
                ("wood", wood + more, 2, more),
                ("glue", glue, 1, 0),
            )
        )
        if differs and not why and "consumption" not in yes:
            return "ask"
        if last.made < order.qty and not {"backorder", "no_backorder"} & set(yes):
            return "ask"
        order.closed, order.wood = True, wood
        for lot, amount in glue_on.items():
            order.glue[lot] -= amount
        for one in order.jobs:
            worked = [end - start for some in one.times.values() for start, end in some]
            one.assumed = not one.gone and not any(worked)
            there = {person for person, some in one.times.items() if some} or one.asked
            one.sole = min(there) if len(there) == 1 else None
        order.at_close, order.closed_at = self.all_times(), now
        order.rates = dict(self.rates)
        order.machine_hours = [self.machine_hours(one) for one in order.jobs]
        self.stock["wood"] -= order.wood + more
        self.stock[order.made] += made
        for lot, amount in order.glue.items():
            self.stock[lot] -= amount
        if "backorder" in yes and made < order.qty:
            order.rest = {"qty": order.qty - made, "before": halfway, "glue": glue_on}
        else:
            halfway = 0
        if order.has_dust:
            first = order.jobs[0]
            dust = first.out - halfway if order.at["dust"] == 0 else made
            if order.at["dust"] == 0 and first.gone:
                dust = made + last.failed + left  # it came off what fails now too
            self.stock["dust"] += dust
        return "ok"
