# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_plm.tests.common import PlmCommon
from odoo.addons.pan_plm.together import refuse_apart, together
from odoo.addons.pan_quality.together import together as of_quality
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install")
class TestUpdate(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.length = cls.env["pan.quality.point"].create(
            {
                "title": "Length",
                "operation_id": cls.bom.operation_ids[0].id,
                "test_type": "measure",
            }
        )

    def test_migration_of_exactly_zero(self):
        """Quality wrote 0 to 0 as almost zero in both versions: nobody changed anything, and the approval counts."""
        self._role(self.new, self.approver)
        limits = {"norm": 0, "tolerance_min": -0.000001, "tolerance_max": 0.000001}
        self.length.write(limits)
        change = self._change()
        zero = {name: [0.0, "0"] for name in limits}
        base = change.base
        step = base["step"][str(self.length.id)]["values"]
        step.update(zero)
        change.sudo().base = base
        self._answer(change, self.approver)
        self.assertTrue(change.has_conflict)
        # What the version before this one saw.
        change.sudo().line_ids.unlink()
        change.sudo().has_conflict = False
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE mrp_bom SET create_date = '2020-01-01' WHERE id = %s",
            [change.new_bom_id.id],
        )
        self._migrate("19.0.1.2.0")
        self.assertFalse(change.line_ids or change.has_conflict)
        self.assertTrue(change.is_approved)

    def _behind(self, *names):
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE ir_module_module SET latest_version = '19.0.1.0.0' WHERE name = ANY(%s)",
            [list(names)],
        )
        self.env.invalidate_all()

    def test_upgrade_in_apps(self):
        """Upgrade on either takes the other along: the module between them needs both."""
        Module = self.env["ir.module.module"]
        both = {"pan_quality", "pan_quality_mrp", "pan_plm", "pan_plm_quality"}
        plm = Module.search([("name", "=", "pan_plm")])
        self.assertNotIn("pan_quality", together(self.env.cr, ["pan_plm"]))
        # What is between them did not change: it is looked through.
        self._behind("pan_quality")
        for ours in (together, of_quality):
            self.assertIn("pan_quality", ours(self.env.cr, ["pan_plm"]))
            self.assertNotIn("pan_plm", ours(self.env.cr, ["pan_shop_floor"]))
        self._behind(*both)
        for name in ("pan_plm", "pan_quality", "mrp"):
            self.assertLessEqual(both, together(self.env.cr, [name]), name)
        plm.button_upgrade()
        modules = Module.search([("name", "in", list(both))])
        self.assertEqual(set(modules.mapped("state")), {"to upgrade"})
        refuse_apart(self.env.cr)

    def test_to_choose_on_a_phone(self):
        """Odoo opens the first kanban of a model there. That of the overview has only buttons of its own."""
        for name, action in (
            ("pan.plm.type", "pan_plm.action_overview"),
            ("pan.quality.team", "pan_quality.action_overview"),
        ):
            Model = self.env[name]
            plain = Model.get_views([(False, "kanban")])["views"]["kanban"]["arch"]
            self.assertNotIn("o_kanban_dashboard", plain)
            self.assertNotIn("<a", plain)
            view = dict((kind, id) for id, kind in self.env.ref(action).views)
            arch = Model.get_view(view["kanban"], "kanban")["arch"]
            self.assertIn("o_kanban_dashboard", arch)

    def test_who_looks(self):
        """Each of ours that needs one of these stops an update that leaves the other one out."""
        ours = self.env["ir.module.module"].search(
            [("name", "=like", r"pan\_%"), ("state", "=", "installed")]
        )
        needs, size = {"pan_quality", "pan_plm"}, 0
        while size != len(needs):
            size = len(needs)
            needs |= {
                module.name
                for module in ours
                if needs & set(module.dependencies_id.mapped("name"))
            }
        self.assertIn("pan_plm_quality", needs)
        for name in needs:
            file_path(f"{name}/migrations/0.0.0/pre-together.py")

    def test_update_of_half(self):
        """On the command line it is told before anything is done."""
        self._behind("pan_quality", "pan_quality_mrp", "pan_plm", "pan_plm_quality")
        self.env.cr.execute(
            """
            UPDATE ir_module_module SET state = 'to upgrade'
            WHERE name IN ('pan_plm', 'pan_plm_quality')
            """
        )
        with self.assertRaisesRegex(UserError, "-u .*pan_plm.*,pan_quality"):
            refuse_apart(self.env.cr)
