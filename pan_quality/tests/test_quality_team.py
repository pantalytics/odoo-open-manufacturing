# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.mail.tests.common import MailCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import file_open, mute_logger

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestOverview(QualityCommon):
    def test_counts(self):
        """The numbers are those of the lists they open, also for the companies somebody sees."""
        team = self.env["pan.quality.team"].create({"name": "Goods"})
        self._point(team_id=team.id)
        self._receipt()
        self._receipt().pan_check_ids.action_pass()
        self._receipt()
        other = self.env["res.company"].create({"name": "Other"})
        self.env["pan.quality.alert"].create(
            [
                {"title": "Open", "team_id": team.id},
                {
                    "title": "Closed",
                    "team_id": team.id,
                    "stage_id": self.env.ref("pan_quality.stage_solved").id,
                },
                {"title": "Elsewhere", "team_id": team.id, "company_id": other.id},
            ]
        )
        for user in (self.worker, self.quality_user):
            seen = team.with_user(user)
            self.assertEqual((seen.check_count, seen.alert_count), (2, 1))
        both = team.with_context(
            allowed_company_ids=(self.env.company | other).ids
        ).with_user(self.env.ref("base.user_root"))
        self.assertEqual(both.alert_count, 2)
        empty = self.env["pan.quality.team"].create({"name": "Empty"})
        self.assertEqual((empty.check_count, empty.alert_count), (0, 0))

    def test_usual_team(self):
        """A control point and a check have one that the overview shows, whatever somebody leaves out or takes away."""
        Team = self.env["pan.quality.team"]
        usual = Team._usual(self.company)
        point = self._point()
        self.assertEqual(point.team_id, usual)
        check = self._receipt().pan_check_ids
        self.assertEqual(check.team_id, usual)
        point.team_id = False
        self.assertEqual(check.team_id, usual)
        self.assertEqual(self._receipt().pan_check_ids.team_id, usual)
        by_hand = self.env["pan.quality.check"].with_user(self.quality_user)
        by_hand = by_hand.create({"title": "By hand", "team_id": False})
        self.assertEqual(by_hand.team_id, usual)
        by_hand.team_id = False
        self.assertEqual(by_hand.team_id, usual)

    def test_usual_team_of_another_company(self):
        Team = self.env["pan.quality.team"]
        Team.create({"name": "Ours", "company_id": self.company.id})
        other = self.env["res.company"].create({"name": "Other"})
        theirs = Team.create({"name": "Theirs", "company_id": other.id})
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", other.id)])
        point = self.env["pan.quality.point"].create(
            {
                "title": "Look",
                "company_id": other.id,
                "picking_type_ids": [(6, 0, warehouse.in_type_id.ids)],
            }
        )
        self.assertEqual(point.team_id, theirs)

    def test_team_that_goes(self):
        """Its checks to do go to the usual team; with none left it stays."""
        Team = self.env["pan.quality.team"]
        usual = Team._usual(self.company)
        others = Team.create([{"name": "Archived"}, {"name": "Deleted"}])
        checks = done = self.env["pan.quality.check"]
        for team in others:
            point = self._point(team_id=team.id, title=team.name)
            check = self._receipt().pan_check_ids.filtered(
                lambda c, point=point: c.point_id == point
            )
            self.assertEqual(check.team_id, team)
            checks |= check
        done = checks[0].copy()
        done.action_pass()
        others[0].active = False
        others[1].unlink()
        self.assertEqual(checks.team_id, usual)
        self.assertEqual(done.team_id, others[0])
        new = self._receipt().pan_check_ids
        self.assertEqual((len(new), new.team_id), (2, usual), "points of an old team")
        with self.assertRaisesRegex(UserError, "there is no other team"):
            Team.search([]).active = False
        checks.search([("state", "=", "none")]).action_pass()
        Team.search([]).active = False
        self.assertFalse(self._point(title="Without a team").team_id)
        new = self._receipt().pan_check_ids
        self.assertTrue(new.team_id.active, "somebody has to see it")

    def test_shared_team_gets_a_company(self):
        """What another company has at it goes to the usual team there, and goods still come in."""
        Team = self.env["pan.quality.team"]
        other = self.env["res.company"].create({"name": "Other"})
        self.env.user.company_ids |= other
        theirs = Team.create({"name": "Theirs", "company_id": other.id})
        shared = Team.create({"name": "Shared", "sequence": 0})
        kind = self.env["stock.warehouse"].search([("company_id", "=", other.id)])
        kind = kind.in_type_id
        there = self._point(
            company_id=other.id, team_id=shared.id, picking_type_ids=[(6, 0, kind.ids)]
        )
        here = self._point(team_id=shared.id)

        def receipt():
            places = {
                "location_id": self.supplier.id,
                "location_dest_id": kind.default_location_dest_id.id,
                "company_id": other.id,
            }
            move = {"product_id": self.product.id, "product_uom_qty": 1, **places}
            picking = self.env["stock.picking"].create(
                {"picking_type_id": kind.id, "move_ids": [(0, 0, move)], **places}
            )
            picking.action_confirm()
            return picking.pan_check_ids

        failed, todo = receipt(), receipt()
        self.assertEqual((failed | todo).team_id, shared)
        failed.action_fail()
        alert = self.env["pan.quality.alert"].create(
            {"title": "Wet", "team_id": shared.id, "company_id": other.id}
        )
        shared.with_user(self.manager).company_id = self.company
        for record in (there, failed, todo, alert):
            self.assertEqual(record.team_id, theirs)
        self.assertEqual(here.team_id, shared)
        self.assertEqual(receipt().team_id, theirs)
        self.assertEqual(failed.action_check_again().team_id, theirs)
        # One that kept it, because of an engineering change.
        self.env.cr.execute(
            "UPDATE pan_quality_point SET team_id = %s WHERE id = %s",
            [shared.id, there.id],
        )
        self.env.invalidate_all()
        self.assertEqual(receipt().team_id, theirs)
        self.assertEqual(there.copy().team_id, theirs)
        there.title = "Look well"
        self.assertEqual(todo.title, "Look well")
        path = "pan_quality/migrations/19.0.1.5.0/post-migration.py"
        with file_open(path) as file:
            code = {}
            exec(compile(file.read(), path, "exec"), code)  # noqa: S102
        code["migrate"](self.env.cr, "19.0.1.4.0")
        self.assertEqual(there.team_id, theirs)


@tagged("post_install", "-at_install")
class TestTeamMigration(QualityCommon):
    def test_fill(self):
        """What was there without a team gets the usual one; a result that was given stays as it is."""
        usual = self.env["pan.quality.team"]._usual(self.company)
        old = self.env["pan.quality.team"].create({"name": "Old", "active": False})
        points = self._point() | self._point(active=False)
        first, last, done = (self._receipt().pan_check_ids for _ in range(3))
        done.action_pass()
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pan_quality_point SET team_id = NULL WHERE id = ANY(%s)",
            [points.ids],
        )
        self.env.cr.execute(
            "UPDATE pan_quality_check SET team_id = NULL WHERE id = ANY(%s)",
            [(first | done).ids],
        )
        self.env.cr.execute(
            "UPDATE pan_quality_check SET team_id = %s WHERE id = %s", [old.id, last.id]
        )
        self.env.invalidate_all()
        with file_open("pan_quality/migrations/19.0.1.4.0/post-migration.py") as file:
            script = {}
            exec(file.read(), script)  # noqa: S102
        script["migrate"](self.env.cr, "19.0.1.3.0")
        self.assertEqual([p.team_id for p in points], [usual, usual])
        self.assertEqual([first.team_id, last.team_id], [usual, usual])
        self.assertFalse(done.team_id)


@tagged("post_install", "-at_install", "mail_gateway")
class TestTeamMail(MailCommon, QualityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.member = cls.env["res.users"].create(
            {
                "name": "Member",
                "login": "quality-member",
                "email": "member@test.example.com",
                "group_ids": [(4, cls.env.ref("pan_quality.group_user").id)],
            }
        )
        cls.team = cls.env["pan.quality.team"].create(
            {
                "name": "Goods",
                "alias_name": "Goods Check",
                "company_id": cls.env.company.id,
                "user_ids": [(6, 0, cls.member.ids)],
            }
        )

    def _mail(self, sender, team=None, subject="Broken", **values):
        with (
            self.mock_mail_gateway(),
            mute_logger("odoo.addons.mail.models.mail_thread"),
        ):
            alert = self.format_and_process(
                self._template,
                sender,
                (team or self.team).alias_email,
                subject=subject,
                target_model="pan.quality.alert",
                target_field="title",
                **values,
            )
        return alert

    _template = """Return-Path: {return_path}
To: {to}
cc: {cc}
Subject: {subject}
From: {email_from}
Date: Mon, 7 Dec 2026 10:00:00 +0000
Message-ID: {msg_id}
MIME-Version: 1.0
Content-Type: text/plain; charset="utf-8"

Two boxes are wet.
"""

    def test_mail_makes_an_alert(self):
        self.assertEqual(self.team.alias_name, "goods-check")
        alert = self._mail(
            '"Vera" <vera@supplier.example.com>', cc="boss@supplier.example.com"
        )
        self.assertEqual((alert.title, alert.name[:2]), ("Broken", "QA"))
        self.assertEqual(alert.team_id, self.team)
        self.assertEqual(alert.company_id, self.team.company_id)
        self.assertIn("vera@supplier.example.com", alert.email_from)
        self.assertIn("boss@supplier.example.com", alert.email_cc)
        self.assertFalse(alert.partner_id, "the vendor is not whoever sends the mail")
        self.assertIn("Two boxes are wet", alert.message_ids[-1].body)
        self.assertEqual(alert.activity_ids.user_id, self.member)

    def test_company_and_stage_of_the_team(self):
        other = self.env["res.company"].create({"name": "Other"})
        team = self.env["pan.quality.team"].create(
            {
                "name": "Elsewhere",
                "alias_name": "elsewhere",
                "alias_domain_id": self.mail_alias_domain.id,
                "company_id": other.id,
            }
        )
        Stage = self.env["pan.quality.alert.stage"]
        Stage.create({"name": "Not ours", "sequence": 0, "team_ids": self.team.ids})
        stage = Stage.create({"name": "Ours", "sequence": 1, "team_ids": team.ids})
        alert = self._mail("vera@supplier.example.com", team, subject="Second")
        self.assertEqual((alert.company_id, alert.stage_id), (other, stage))

    def test_who_may_send(self):
        """Community's own setting: whoever it keeps out makes nothing."""
        self.team.alias_contact = "partners"
        self.assertEqual(self.team.alias_id.alias_contact, "partners")
        self.assertFalse(self._mail("stranger@example.com", subject="Stranger"))
        self.env["res.partner"].create({"name": "V", "email": "known@example.com"})
        self.assertTrue(self._mail("known@example.com", subject="Known"))

    def test_address(self):
        """Only made when there is one, unique, and only a manager changes it."""
        team = self.env["pan.quality.team"].create({"name": "No address"})
        self.assertFalse(team.alias_id)
        with self.assertRaises(UserError):
            team.alias_name = "goods-check"
        team.alias_name = "third"
        self.assertEqual(self._mail("a@example.com", team, "Third").team_id, team)
        team.with_user(self.member).write({"alias_name": "mine"})
        team.invalidate_recordset()
        self.assertEqual(team.alias_name, "third", "Odoo leaves it as it was")
        none = self.env["pan.quality.team"].create({"name": "None"})
        with self.assertRaises(AccessError):
            none.with_user(self.member).write({"alias_name": "mine"})
        alias = team.alias_id
        team.unlink()
        self.assertFalse(alias.exists())
