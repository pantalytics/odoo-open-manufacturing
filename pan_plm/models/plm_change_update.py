# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import api, models
from odoo.exceptions import UserError
from odoo.fields import Command

from .mrp_bom import COPYING
from .plm_snapshot import MODELS, PARTS


class PanPlmChange(models.Model):
    """The current version was changed while this change was open. Nothing is merged in silence: what this change would
    undo of a colleague is named, and somebody says per line whose it is."""

    _inherit = "pan.plm.change"

    def _undone(self):
        """What the current version got since, and the new version does not have: (key, row, mine)."""
        self.ensure_one()
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        base = self.base or {}
        current, new = self._take_current(base), self._take_new(base)
        result = []
        for key, row in Snapshot._keyed_difference(base, current):
            theirs = current.get(row["kind"], {}).get(key)
            mine = new.get(row["kind"], {}).get(key)
            if row["action"] == "remove":
                if mine:
                    result.append((key, row, Snapshot._amount(mine)))
            elif row["action"] == "add" or not mine:
                if not mine:
                    result.append((key, row, ""))
            else:
                name = row["field_name"]
                if theirs["values"][name][0] != mine["values"][name][0]:
                    result.append((key, row, mine["values"][name][1]))
        return result

    def action_up_to_date(self):
        """From here on this change is compared with the current version. When it undoes something: whose is it."""
        self._take_row()
        self._refuse_unless("progress", "scheduled")
        for change in self.filtered("has_conflict"):
            if change._undone():
                return self.env["pan.plm.update.wizard"]._open(change)
            change._bring_up_to_date()
        return True

    def _current_state(self):
        """What the dialog showed: to know whether it is still like that."""
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        return Snapshot._fingerprint(self._take_current(), self._take_new())

    def _bring_up_to_date(self, theirs=()):
        """`theirs`: the (kind, key, field) of what is taken over from the current version."""
        self.ensure_one()
        current = self._current_bom().sudo()
        if self.new_bom_id and not current.active:
            raise UserError(self.env._("%s is archived.", current.display_name))
        change = self.sudo()
        rows = change._undone()
        documents = change._current_documents()
        there = change._by_key(current, documents)
        here = change._by_key(change.new_bom_id, change._own_documents())
        change._match_parts(current, documents, change.base or {})
        left = change._take_theirs(there, here, theirs)
        version = (current or change.product_tmpl_id).pan_version + 1
        change.new_bom_id.write(
            {"pan_version": version, "pan_previous_bom_id": current.id}
        )
        change.write(
            {
                "bom_id": current.id,
                "base": change._take_current(),
                "version": version,
                "state": "progress",
            }
        )
        taken = set(theirs) - left
        undone = [
            (row, mine)
            for key, row, mine in rows
            if (row["kind"], key, row["field_name"] or "") not in taken
            # A step of an operation that was taken out went with it, whatever was chosen for it.
            and (row["action"] != "remove" or here[row["kind"], key].exists())
        ]
        if undone:
            self.message_post(body=self._undone_text(undone))
        self._ask_approvers()

    def _undone_text(self, undone):
        items = Markup("").join(
            Markup("<li>%s: %s → %s</li>")
            % (
                " ".join(
                    filter(
                        None,
                        [
                            row["name"],
                            self._field_label(row["kind"], row["field_name"]),
                        ],
                    )
                ),
                row["new_value"] or "✗",
                mine or "✗",
            )
            for row, mine in undone
        )
        text = self.env._("Undone of the current version:")
        return Markup("%s<ul>%s</ul>") % (text, items)

    @api.model
    def _field_label(self, kind, name):
        line = self.env["pan.plm.change.line"].new({"kind": kind, "field_name": name})
        return line.field_label if name else ""

    # -- taking over ---------------------------------------------------------------------------

    @api.model
    def _part_fields(self):
        """In this order: a component refers to its operation."""
        return {kind: field for kind, (field, _names) in PARTS.items()}

    def _parts(self, bom, kind):
        if kind == "bom":
            return bom
        return bom.with_context(active_test=False)[self._part_fields()[kind]]

    def _part_kinds(self):
        return ["bom", *self._part_fields()]

    def _by_key(self, bom, documents):
        """The parts of a version, by the key they have in the difference."""
        Snapshot = self.env["pan.plm.snapshot"]
        known = self.base or {}
        result = {("bom", "bom"): bom}
        for kind in self._part_fields():
            records = self._parts(bom, kind)
            if "active" in records._fields:
                records = records.filtered("active")
            for record, key in Snapshot._keys(records, known.get(kind, {})).items():
                result[kind, key] = record
        return result

    def _take_theirs(self, there, here, theirs):
        """Per part of the current version: the new version gets it, gets its value, or loses it.
        Returns the (kind, key, field) of what has no place in it."""
        kinds = self._part_kinds()
        names = {}
        for kind, key, field in sorted(theirs, key=lambda one: kinds.index(one[0])):
            names.setdefault((kind, key), []).append(field)
        gone = [one for one in names if not there.get(one)]
        # An operation goes last: what was in it can be in another one now, and what still is goes with it.
        operations = [one for one in gone if one[0] == "operation"]
        for one in gone:
            if one in here and one not in operations:
                here[one].unlink()
        left = set()
        for (kind, key), fields in names.items():
            part = there.get((kind, key))
            mine = here.get((kind, key))
            if not part:
                continue
            if not mine:
                copy = self._copy_part(part)
                if copy:
                    here[kind, key] = copy
                else:
                    left |= {(kind, key, name) for name in fields}
                continue
            homeless = [name for name in fields if self._has_no_place(part, name)]
            left |= {(kind, key, name) for name in homeless}
            fits = [name for name in fields if name and name not in homeless]
            mine.write(self._values_of(part, fits))
        for one in operations:
            if one in here:
                here[one].unlink()
        return left

    @api.model
    def _has_no_place(self, there, name):
        """This value of the current version means something else in the new one."""
        return False

    def _values_of(self, there, names):
        """Of one part, to write at once: one can be refused without the other, as a unit of another product."""
        return {
            name: there._fields[name].convert_to_write(self._mapped(there, name), there)
            for name in names
        }

    def _copy_part(self, there):
        """The same part in the new version; nothing when what it belongs to is not there."""
        default = {
            name: self._mapped(there, name)
            for name in ("operation_id", "blocked_by_operation_ids")
            if name in there._fields
        }
        if "bom_id" in there._fields and there._fields["bom_id"].store:
            default["bom_id"] = self.new_bom_id.id
        for name in ("operation_id", "blocked_by_operation_ids"):
            if name in default and there._fields[name].type == "many2many":
                default[name] = [Command.set(default[name].ids)]
            elif name in default:
                default[name] = default[name].id
        return there.with_context(**{COPYING: True}).copy(default)

    def _mapped(self, there, name):
        """The value, with the operations of the new version for those of the current one."""
        value = there[name]
        if there._fields[name].comodel_name != MODELS["operation"]:
            return value
        operations = self.new_bom_id.with_context(active_test=True).operation_ids
        return operations.filtered(lambda o: o.pan_origin_ref in value.ids)
