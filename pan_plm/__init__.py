from . import controllers
from . import models
from . import wizard


def uninstall_hook(env):
    """The files of changes go with the changes. Those of old versions stay with their bill of materials."""
    env["ir.attachment"].sudo().search([("res_model", "=", "pan.plm.change")]).unlink()
