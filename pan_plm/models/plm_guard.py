# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).


def own_defaults(records, defaults, names):
    """What only our methods write has the default of the field, not one from the context or of a user."""
    for name in names & defaults.keys():
        field = records._fields[name]
        if field.default:
            defaults[name] = field.default(records)
        else:
            del defaults[name]
    return defaults


def without(vals, names):
    return {name: value for name, value in vals.items() if name not in names}
