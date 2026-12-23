"""``xtd_ai_user_skill`` is now part of ``xtd_ai``.

Its records and XML ids are handed over to ``xtd_ai`` and the old module is
removed from the module list, without uninstalling it (that would drop the data).
"""

OLD = "xtd_ai_user_skill"


def migrate(cr, version):
    cr.execute("SELECT id, state FROM ir_module_module WHERE name = %s", [OLD])
    old = cr.fetchone()
    if not old or old[1] not in ("installed", "to upgrade", "to remove"):
        # The skills are new on this database: post-migration applies the default
        cr.execute(
            """
            INSERT INTO ir_config_parameter (key, value)
            VALUES ('xtd_ai.migration.new_user_skills', '1')
            """
        )
    if not old:
        return
    old_id = old[0]
    cr.execute("SELECT id FROM ir_module_module WHERE name = 'xtd_ai'")
    new_id = cr.fetchone()[0]
    # Models and inherited fields are declared by both modules: drop the duplicates
    cr.execute(
        """
        DELETE FROM ir_model_data o USING ir_model_data n
         WHERE o.module = %s AND n.module = 'xtd_ai' AND n.name = o.name
        """,
        [OLD],
    )
    cr.execute("UPDATE ir_model_data SET module = 'xtd_ai' WHERE module = %s", [OLD])
    for table in ("ir_model_constraint", "ir_model_relation"):
        cr.execute(
            f"""
            DELETE FROM {table} o USING {table} n
             WHERE o.module = %s AND n.module = %s AND n.name = o.name
            """,  # noqa: S608 (fixed table names)
            [old_id, new_id],
        )
        cr.execute(
            f"UPDATE {table} SET module = %s WHERE module = %s",  # noqa: S608
            [new_id, old_id],
        )
    cr.execute(
        "DELETE FROM ir_model_data WHERE module = 'base' AND name = %s",
        [f"module_{OLD}"],
    )
    cr.execute("DELETE FROM ir_module_module WHERE id = %s", [old_id])
