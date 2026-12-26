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
        check["state"] = "pass" if good else "fail"
        return "ok"

    def on_again(self, job, order, op, person, at, now):
        check, why = self.step_of(job, op)
        if why:
            return why
        if order.closed or check["state"] == "none":
            return "error"
        check.update(state="none", turn=check["turn"] + 1)
        return "ok"

    # what people cost

    def all_times(self):
        return {
            job: {person: [list(t) for t in some] for person, some in job.times.items()}
            for job in self.jobs.values()
        }

    def labour(self, job, now, worked=None):
        """Of everybody who worked here: their hours, shared with what else they did at that moment."""
        rates = job.order.rates or self.rates
        worked = worked or self.all_times()
        total = 0
        for person, times in worked[job].items():
            others = [
                (start, end or now)
                for other, some in worked.items()
                for start, end in some.get(person, [])
                if other is not job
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
            job.times[person] += [list(time) for time in times]
            job.order.at_close[job][person] += [list(time) for time in times]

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
