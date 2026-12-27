# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.mail.tests.common import MailCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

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
