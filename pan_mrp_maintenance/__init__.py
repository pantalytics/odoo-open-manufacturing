from . import models


def post_init_hook(env):
    env["maintenance.stage"]._pan_confirm_open()


def uninstall_hook(env):
    """Without this module nothing would ever take the time off of a work center away again."""
    env["maintenance.request"].search(
        [("pan_leave_id", "!=", False)]
    ).pan_leave_id.unlink()
