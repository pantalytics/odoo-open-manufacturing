from . import controllers
from . import models
from . import wizard


def post_init_hook(env):
    """Files that were on a bill of materials already are its design files."""
    env["product.document"]._pan_adopt()


def uninstall_hook(env):
    """The files of changes go with the changes. Those of old versions stay with their bill of materials."""
    env["ir.attachment"].sudo().search([("res_model", "=", "pan.plm.change")]).unlink()
