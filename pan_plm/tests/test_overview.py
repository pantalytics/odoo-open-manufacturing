# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger

from .common import PlmCommon

MAIL = """From: "Ann" <{sender}>
To: {to}
Cc: bob@example.com
Subject: {subject}
Message-Id: <{number}@example.com>
Content-Type: multipart/mixed; boundary="cut"

--cut
Content-Type: text/plain; charset="utf-8"

The legs are loose.
--cut
Content-Type: text/plain; name="legs.txt"
Content-Disposition: attachment; filename="legs.txt"

loose
--cut--
"""


@tagged("post_install", "-at_install")
class TestOverview(PlmCommon):
    def _counts(self, user):
        self.env.flush_all()
        self.env.invalidate_all()
        kind = self.type.with_user(user)
        return (
            kind.change_count,
            kind.my_approval_count,
            kind.approval_count,
            kind.ready_count,
        )

    def _found(self, user, name):
        Change = self.env["pan.plm.change"].with_user(user)
        found = Change.search([("type_id", "=", self.type.id), (name, "=", True)])
        rest = Change.search([("type_id", "=", self.type.id), (name, "=", False)])
        self.assertFalse(found & rest)
        self.assertEqual(
            len(found | rest), Change.search_count([("type_id", "=", self.type.id)])
        )
        return found

    def test_numbers(self):
        self._role(self.review, self.approver)
        self._change(start=False)
        change, ready = self._change(), self._change()
        self.assertEqual(self._counts(self.approver), (3, 0, 0, 0))
        (change | ready).write({"stage_id": self.review.id})
        self.assertEqual(self._counts(self.approver), (3, 2, 2, 0))
        self.assertEqual(self._counts(self.engineer), (3, 0, 2, 0))
        self._answer(ready, self.approver)
        ready.stage_id = self.ready
        self.assertEqual(self._counts(self.approver), (3, 1, 1, 1))
        self.assertEqual(self._found(self.approver, "waits_for_me"), change)
        self.assertFalse(self._found(self.engineer, "waits_for_me"))
        self.assertEqual(self._found(self.engineer, "waits_for_approval"), change)
        self.assertEqual(self._found(self.engineer, "is_ready"), ready)
        # Changed after it was approved: asked again, and not ready.
        self._line(ready.new_bom_id, self.wood).product_qty = 9
        self.assertEqual(self._counts(self.approver), (3, 2, 2, 0))
        ready.action_cancel()
        self.assertEqual(self._counts(self.approver), (2, 1, 1, 0))

    def test_card_opens_what_it_counts(self):
        action = self.type.with_context(pan_filter="to_approve").action_changes()
        self.assertEqual(action["domain"], [("type_id", "=", self.type.id)])
        self.assertEqual(action["context"]["search_default_to_approve"], 1)

    # -- mail -----------------------------------------------------------------------------------

    def _mail(self, sender="ann@example.com", subject="Loose legs", number=1):
        text = MAIL.format(
            sender=sender,
            to=self.type.alias_id.display_name,
            subject=subject,
            number=number,
        )
        self.env["mail.thread"].message_process("pan.plm.change", text)
        return self.env["pan.plm.change"].search([("type_id", "=", self.type.id)])

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        domain = cls.env["mail.alias.domain"].create({"name": "plm.example.com"})
        cls.env.company.alias_domain_id = domain
        cls.type.write({"alias_name": "legs", "alias_domain_id": domain.id})

    @mute_logger("odoo.addons.mail.models.mail_thread")
    def test_mail_makes_a_change(self):
        change = self._mail()
        self.assertEqual(
            (change.name, change.state, change.stage_id, change.email_from),
            ("Loose legs", "draft", self.new, '"Ann" <ann@example.com>'),
        )
        self.assertIn("bob@example.com", change.email_cc)
        self.assertFalse(change.user_id or change.product_tmpl_id)
        self.assertNotEqual(change.number, "/")
        self.assertIn(
            "The legs are loose",
            change.message_ids[-1].body or str(change.message_ids.mapped("body")),
        )
        self.assertEqual(change.message_ids.attachment_ids.name, "legs.txt")
        change = change.with_user(self.engineer)
        with self.assertRaises(UserError):
            change.action_start()
        with Form(change) as form:
            form.user_id = self.engineer
        with Form(change) as form:
            form.product_tmpl_id = self.bom.product_tmpl_id
            form.bom_id = self.bom
        change.action_start()
        self.assertEqual(change.state, "progress")
        # The answer to it is a message on the same change.
        self.assertEqual(self._mail(), change)

    @mute_logger("odoo.addons.mail.models.mail_thread")
    def test_mail_of_somebody_without_rights(self):
        new_test_user(
            self.env, "plm-nobody", groups="base.group_user", email="no@example.com"
        )
        change = self._mail(sender="no@example.com", subject="")
        self.assertEqual(len(change), 1)
        self.assertEqual(change.name, "No Subject")

    def test_every_type_has_an_alias(self):
        for kind in self.env["pan.plm.type"].search([]):
            self.assertEqual(kind.alias_id.alias_model_id.model, "pan.plm.change")
            self.assertIn(str(kind.id), kind.alias_defaults)

    def test_a_change_by_hand_needs_its_product(self):
        form = Form(self.env["pan.plm.change"].with_user(self.engineer))
        form.name = "Loose"
        with self.assertRaises(AssertionError):
            form.save()
