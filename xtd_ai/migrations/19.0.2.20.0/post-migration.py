from odoo import SUPERUSER_ID, Command, api


def migrate(cr, version):
    """Database that did not have the user skills: every AI user may create them.

    The link is ``noupdate`` data on an existing group, so the upgrade skips it.
    Where ``xtd_ai_user_skill`` was installed, the administrator's choice stays.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    flag = env["ir.config_parameter"].search(
        [("key", "=", "xtd_ai.migration.new_user_skills")]
    )
    if not flag:
        return
    env.ref("xtd_ai.group_xtd_ai_user").implied_ids = [
        Command.link(env.ref("xtd_ai.group_xtd_ai_skill_author").id)
    ]
    flag.unlink()
