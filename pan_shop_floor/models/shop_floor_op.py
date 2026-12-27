# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import math
import time
from datetime import timedelta

from odoo import api, fields, models

KEEP_DAYS = 90
# How many wrong ones before it waits, and after how long they are forgotten. A tablet has the typing errors of everybody.
TRIES = {
    "employee": (5, timedelta(days=1)),
    "user": (10, timedelta(hours=1)),
}
LONGEST = timedelta(hours=1)


class PanShopFloorOp(models.Model):
    """What a tablet sent, one row per tap. The number of a tap is unique, so it is booked once, however often the
    tablet sends it; a tap that comes again gets the answer of the first time."""

    _name = "pan.shop.floor.op"
    _description = "Shop Floor Tap"
    _order = "id desc"

    uid = fields.Char(required=True, readonly=True)
    kind = fields.Char(readonly=True)
    user_id = fields.Many2one("res.users", readonly=True, ondelete="cascade")
    employee_id = fields.Many2one("hr.employee", readonly=True, ondelete="set null")
    workorder_id = fields.Many2one(
        "mrp.workorder", readonly=True, ondelete="cascade", index="btree_not_null"
    )
    production_id = fields.Many2one(
        "mrp.production", readonly=True, ondelete="cascade", index="btree_not_null"
    )
    result = fields.Json(readonly=True)
    before = fields.Json(
        readonly=True, help="How the work order was before Done, for Undo Done."
    )

    _uid_uniq = models.Constraint("unique (uid)", "This tap was sent already.")

    @api.model
    def _take(self, uid, kind):
        """A new record, or nothing when this number was taken before. A second request with the same number at the
        same moment waits here, and is run again by Odoo with what the first one did."""
        self.env.cr.execute(
            """INSERT INTO pan_shop_floor_op (uid, kind, user_id, create_uid, create_date, write_uid, write_date)
               VALUES (%s, %s, %s, %s, now() at time zone 'UTC', %s, now() at time zone 'UTC')
               ON CONFLICT (uid) DO NOTHING RETURNING id""",
            [uid, kind, self.env.uid, self.env.uid, self.env.uid],
        )
        row = self.env.cr.fetchone()
        return self.sudo().browse(row[0] if row else [])

    @api.model
    def _earlier(self, uid):
        return self.sudo().search(
            [("uid", "=", uid), ("user_id", "=", self.env.uid)], limit=1
        )

    @api.autovacuum
    def _gc_ops(self):
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search([("create_date", "<", limit)], limit=10000).unlink()


class PanShopFloorPass(models.Model):
    """Who signed in on which tablet, and until when. The tablet holds the signed number of this row."""

    _name = "pan.shop.floor.pass"
    _description = "Shop Floor Sign In"

    user_id = fields.Many2one(
        "res.users", required=True, readonly=True, ondelete="cascade"
    )
    employee_id = fields.Many2one(
        "hr.employee", required=True, readonly=True, index=True, ondelete="cascade"
    )
    until = fields.Float("Until", required=True, readonly=True)
    ended = fields.Float(
        "Ended",
        readonly=True,
        help="Signed out, another PIN or badge, or archived.",
    )

    def _end(self):
        self.filtered(lambda p: not p.ended).ended = time.time()

    def _is_good(self, moment):
        self.ensure_one()
        return moment < self.until and (not self.ended or moment < self.ended)

    @api.autovacuum
    def _gc_passes(self):
        # A tap can come a day after its pass was over.
        self.sudo().search(
            [("until", "<", time.time() - 2 * 24 * 3600)], limit=10000
        ).unlink()


class PanShopFloorTry(models.Model):
    """Wrong badges and PINs: per user of Odoo, so per tablet, and per employee whose PIN was guessed. The right PIN of
    one employee says nothing about the guesses at another."""

    _name = "pan.shop.floor.try"
    _description = "Shop Floor Sign In Attempts"

    user_id = fields.Many2one("res.users", readonly=True, ondelete="cascade")
    employee_id = fields.Many2one("hr.employee", readonly=True, ondelete="cascade")
    count = fields.Integer(readonly=True)
    last = fields.Datetime(readonly=True)
    until = fields.Datetime(readonly=True)

    _user_uniq = models.Constraint("unique (user_id)", "One row per user.")
    _employee_uniq = models.Constraint("unique (employee_id)", "One row per employee.")

    @api.model
    def _of(self, record):
        """The row of a user or an employee, taken: guessing in ten requests at once counts as ten."""
        column = {"res.users": "user_id", "hr.employee": "employee_id"}[record._name]
        self.env.cr.execute(
            f"""INSERT INTO pan_shop_floor_try ({column}, count) VALUES (%s, 0)
                ON CONFLICT ({column}) DO UPDATE SET count = pan_shop_floor_try.count RETURNING id""",
            [record.id],
        )
        row = self.sudo().browse(self.env.cr.fetchone()[0])
        row.invalidate_recordset()
        return row

    def _minutes_to_wait(self):
        now = fields.Datetime.now()
        waits = [row.until - now for row in self if row.until and row.until > now]
        return math.ceil(max(waits).total_seconds() / 60) if waits else 0

    def _wrong(self):
        """Every wrong one after the first few makes the wait twice as long."""
        now = fields.Datetime.now()
        for row in self:
            allowed, forget = TRIES["user" if row.user_id else "employee"]
            count = row.count if row.last and row.last > now - forget else 0
            count += 1
            wait = timedelta()
            if count >= allowed:
                wait = min(timedelta(minutes=2 ** min(count - allowed, 6)), LONGEST)
            row.write({"count": count, "last": now, "until": wait and now + wait})

    def _right(self):
        self.write({"count": 0, "until": False})
