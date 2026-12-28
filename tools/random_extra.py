# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""The model of `random_run.py` for what not every order has: serial numbers, quality checks, and what people cost."""


class Extra:
    """What has to happen, beside the times and amounts of `random_model.py`."""

    # serial numbers of what is made

    def on_lot(self, job, order, op, person, at, now):
        if order.closed:
            return "closed"
        if op.get("generate"):
            # The server makes up the numbers: they are read from its answer.
            order.serials += [None] * (order.qty - len(order.serials))
            return "ok"
        name = op["name"]
        if op.get("remove"):
            if name in order.serials:
                order.serials.remove(name)
            return "ok"
        if name in self.serials() or len(order.serials) >= order.qty:
            return "lot"
        order.serials.append(name)
        return "ok"

    def serials(self):
        """Every number that is taken: also of what failed, or was closed."""
        orders = {job.order for job in self.jobs.values()}
        return {n for order in orders for n in [*order.serials, *order.failed_serials]}

    # a backorder of what is halfway

    def halfway(self, order):
        """How many were sawn and not finished, and what is in them: wood, and glue by lot."""
        first, last = order.jobs
        rest = max(order.qty - last.made, 0)
        halfway = min(max(first.out - last.failed - last.made, 0), rest)

        def inside(what, used, each):
            if order.at[what] != 0:
                return 0
            if first.gone:  # booked at the last one, for what was made there
                used -= each * (last.made + last.failed)
            return max(min(halfway * each, used), 0)

        glue, left = {}, inside("glue", sum(order.glue.values()), 1)
        for lot, amount in reversed(order.glue.items()):
            if left and amount:
                glue[lot] = min(left, amount)
                left -= glue[lot]
        return halfway, inside("wood", order.wood, 2), glue

    def go_on(self, old, new):
        """`new` is the backorder of `old`."""
        rest = old.rest
        first = new.jobs[0]
        first.before, first.gone = rest["before"], rest["before"] == rest["qty"]
        new.glue = dict(reversed(rest["glue"].items()))
        for before, after in zip(old.jobs, new.jobs, strict=True):
            after.asked = before.asked
            if not after.gone:
                after.checks = {
                    title: {"state": "none", "turn": 0} for title in before.titles
                }
            after.titles = before.titles
        old.rest = None

    # the office

    def cancel(self, order, now):
        for job in order.jobs:
            for person in list(job.times):
                if time := job.open_time(person):
                    time[1] = max(now, time[0])
            # What was not answered is gone; the answer before it stays.
            for title, check in list(job.checks.items()):
                if check["state"] == "none":
                    check["state"] = check.get("last")
                    if not check["state"]:
                        del job.checks[title]
        order.closed = order.cancelled = True
        order.rates = dict(self.rates)

    def mine(self, person):
        """My Work: what this person is asked to do, and orders to close."""
        found = set()
        for job in self.jobs.values():
            order = job.order
            to_close = job.place and all(one.over for one in order.jobs)
            if person in job.asked and not order.closed and not job.gone:
                if not job.done or to_close:
                    found.add(job.id)
        return found

    # quality checks

    def show(self, job, steps):
        """What a tablet shows: the server numbers its checks."""
        for step in steps:
            check = job.checks[step["title"]]
            self.steps.setdefault(step["id"], (check, check["turn"]))

    def step_of(self, job, op):
        if not job.done and (why := self.closed(job)):
            return None, why
        check, turn = self.steps[op["step"]]
        return check, None if check["turn"] == turn else "changed"

    def on_step(self, job, order, op, person, at, now):
        check, why = self.step_of(job, op)
        if why:
            return why
        if check["state"] != "none":
            return "changed"
        if order.closed:
            return "error"
        good = 9 <= op["measure"] <= 11 if "measure" in op else op["result"] == "pass"
        if not good and "measure" in op and "confirm_measure" not in op.get("yes", []):
            return "ask"
        check["state"] = "pass" if good else "fail"
        return "ok"

    def on_again(self, job, order, op, person, at, now):
        check, why = self.step_of(job, op)
        if why:
            return why
        if order.closed or check["state"] == "none":
            return "error"
        check.update(state="none", turn=check["turn"] + 1, last=check["state"])
        return "ok"

    # what people cost

    def all_times(self):
        return {
            job: {person: [list(t) for t in some] for person, some in job.times.items()}
            for job in self.jobs.values()
        }

    def labour(self, job, now, worked=None):
        """Of everybody who worked here: their hours, shared with what else they did at that moment. When a job was done
        that nobody timed is not known: its hours are shared with nothing."""
        rates = job.order.rates or self.rates
        worked = worked or self.all_times()
        total = 0
        for person, times in worked[job].items():
            others = [
                (start, end or now)
                for other, some in worked.items()
                for start, end in some.get(person, [])
                if other is not job and not other.assumed and not job.assumed
            ]
            for start, end in times:
                if not end:
                    continue
                cuts = {start, end, *(m for one in others for m in one)}
                cuts = sorted(m for m in cuts if start <= m <= end)
                for begin, stop in zip(cuts, cuts[1:], strict=False):
                    at_once = 1 + sum(a <= begin and b >= stop for a, b in others)
                    hours = (stop - begin).total_seconds() / 3600
                    total += hours * rates[person] / at_once
        return total

    def book(self, job, times):
        """Odoo booked the expected time of a job nobody timed: it is of the only one who was there, if any."""
        person = job.sole
        if person:
            for some in (job.times, job.order.at_close[job]):
                some.setdefault(person, []).extend(list(time) for time in times)

    def close_labour(self, order):
        """What people cost at the moment an order was closed: work of later does not change what was booked."""
        return sum(
            self.labour(job, order.closed_at, order.at_close) for job in order.jobs
        )

    def machine_hours(self, job):
        """However many people were at it."""
        hours, last = 0, None
        for start, end in sorted(
            (s, e) for some in job.times.values() for s, e in some
        ):
            start = max(start, last) if last else start
            if end > start:
                hours += (end - start).total_seconds() / 3600
            last = max(last, end) if last else end
        return hours
