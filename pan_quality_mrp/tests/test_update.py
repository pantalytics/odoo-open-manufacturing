# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_quality.together import refuse_apart, together
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestUpdate(TransactionCase):
    def setUp(self):
        super().setUp()
        self.modules = self.env["ir.module.module"].search(
            [("name", "in", ["pan_quality", "pan_quality_mrp"])]
        )
        self.env.cr.execute(
            "UPDATE ir_module_module SET latest_version = '19.0.1.0.0' WHERE id = ANY(%s)",
            [self.modules.ids],
        )
        self.env.invalidate_all()
        self.mrp = self.modules.filtered(lambda m: m.name == "pan_quality_mrp")

    def test_upgrade_in_apps(self):
        """Upgrade on the one that needs the other takes both."""
        self.mrp.button_upgrade()
        self.assertEqual(set(self.modules.mapped("state")), {"to upgrade"})
        refuse_apart(self.env.cr)

    def test_update_of_half(self):
        """On the command line it is told before anything is done; what is not behind is left alone."""
        self.mrp.state = "to upgrade"
        self.env.flush_all()
        with self.assertRaisesRegex(UserError, "-u .*pan_quality,pan_quality_mrp"):
            refuse_apart(self.env.cr)
        self.env.cr.execute(
            "UPDATE ir_module_module SET latest_version = '19.0.99.0.0' WHERE name = 'pan_quality'"
        )
        self.assertNotIn("pan_quality", together(self.env.cr, ["pan_quality_mrp"]))
