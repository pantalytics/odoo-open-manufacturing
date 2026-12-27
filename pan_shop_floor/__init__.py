from . import controllers, models


def turn_on_work_orders(env):
    """Without the setting Work Orders there are no work centers and no work orders, so nothing on a tablet. As the
    settings do it; it stays on when this module goes, for then there are work orders."""
    env.ref("base.group_user").sudo()._apply_group(env.ref("mrp.group_mrp_routings"))
