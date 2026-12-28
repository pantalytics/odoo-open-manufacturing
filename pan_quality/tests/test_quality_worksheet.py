# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from .common import QualityCommon, pdf, png


@tagged("post_install", "-at_install")
class TestWorksheet(QualityCommon, HttpCase):
    def setUp(self):
        super().setUp()
        self.content = pdf("One", "Two")
        self.point = self._point(
            worksheet_document=self.content, worksheet_document_page=2
        )
        self.picking = self._receipt()
        self.check = self.picking.pan_check_ids
        self.url = f"/web/content/pan.quality.check/{self.check.id}/worksheet_document"

    def _get(self, url, login):
        self.authenticate(login, login)
        return self.url_open(url)

    def test_only_a_pdf(self):
        for content in (png(), base64.b64encode(b"<html><script>1</script></html>")):
            with self.assertRaisesRegex(ValidationError, "not a PDF"):
                self.point.worksheet_document = content
        self.point.worksheet_document = False
        self.assertFalse(self.check.has_worksheet)

    def test_who_does_the_check_reads_it(self):
        wizard = self._wizard(self.picking.button_validate())
        self.assertTrue(wizard.has_worksheet)
        self.assertEqual(wizard.worksheet_document_page, 2)
        answer = self._get(self.url, "q_worker")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.content, base64.b64decode(self.content))
        self.assertEqual(answer.headers["Content-Type"], "application/pdf")
        same = self._get(self.check._worksheet()["url"], "q_worker")
        self.assertEqual(same.content, answer.content)

    def test_nobody_else(self):
        """Not without rights on checks, not of another company, and nothing else through it."""
        company = self.env["res.company"].create({"name": "Other"})
        new_test_user(self.env, "q_nobody", "base.group_user")
        new_test_user(
            self.env,
            "q_other",
            "stock.group_stock_user",
            company_id=company.id,
            company_ids=[(6, 0, company.ids)],
        )
        file = self.env["ir.attachment"].search(
            [
                ("res_model", "=", self.point._name),
                ("res_id", "=", self.point.id),
                ("res_field", "=", "worksheet_document"),
            ]
        )
        self.assertEqual(len(file), 1)
        for login in ("q_nobody", "q_other"):
            for url in (self.url, f"/web/content/{file.id}"):
                answer = self._get(url, login)
                self.assertNotEqual(answer.status_code, 200, (login, url))
        self.authenticate(None, None)
        self.assertNotEqual(self.url_open(self.url).status_code, 200)
        own = self.env["ir.attachment"].create({"name": "secret", "raw": b"secret"})
        self.assertNotEqual(
            self._get(f"/web/content/{own.id}", "q_worker").status_code, 200
        )
