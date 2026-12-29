# -*- coding: utf-8 -*-

OLD_MODULE = "xtendoo_xtd_theme"
NEW_MODULE = "xtendoo_xtd_dashboard"


# Bloques que existían solo para desactivarlos justo después de crearlos. Odoo no
# purga los registros huérfanos de un módulo que se está instalando.
KEPT_BLOCKS = (
    "kpi_sales", "kpi_orders", "kpi_purchase_orders", "kpi_invoiced",
    "sales_chart", "activities", "top_products", "order_status",
)


def _remove_obsolete_blocks(cr):
    cr.execute(
        """
        SELECT id, res_id, model
          FROM ir_model_data
         WHERE module = %s
           AND model IN ('xtd.dashboard.block', 'xtd.dashboard.layout')
           AND name ~ '^xtd_dashboard_(block|layout)_'
           AND regexp_replace(name, '^xtd_dashboard_(block|layout)_', '') != ALL(%s)
        """,
        (OLD_MODULE, list(KEPT_BLOCKS)),
    )
    rows = cr.fetchall()
    if not rows:
        return
    block_ids = [res_id for _id, res_id, model in rows if model == "xtd.dashboard.block"]
    if block_ids:
        # Los diseños que los usaran caen en cascada.
        cr.execute("DELETE FROM xtd_dashboard_block WHERE id = ANY(%s)", (block_ids,))
    cr.execute("DELETE FROM ir_model_data WHERE id = ANY(%s)", ([row[0] for row in rows],))


def _backup_user_choices(cr):
    """Al instalar un módulo Odoo escribe también los datos ``noupdate``: se
    guardan el diseño global y la página de inicio para reponerlos después."""
    cr.execute("SELECT to_regclass('xtd_dashboard_layout')")
    if not cr.fetchone()[0]:
        return
    cr.execute(
        """
        CREATE TABLE xtd_dashboard_layout_backup AS
        SELECT id, sequence, size, visible, config FROM xtd_dashboard_layout
        """
    )
    cr.execute(
        """
        CREATE TABLE xtd_dashboard_home_backup AS
        SELECT u.id, u.action_id
          FROM res_users AS u
          JOIN ir_model_data AS d ON d.res_id = u.id AND d.model = 'res.users'
         WHERE d.module = 'base' AND d.name = 'user_admin'
        """
    )


def post_init_hook(env):
    env.cr.execute("SELECT to_regclass('xtd_dashboard_layout_backup')")
    if not env.cr.fetchone()[0]:
        return
    env.flush_all()
    env.cr.execute(
        """
        UPDATE xtd_dashboard_layout AS l
           SET sequence = b.sequence, size = b.size, visible = b.visible, config = b.config
          FROM xtd_dashboard_layout_backup AS b
         WHERE l.id = b.id;
        UPDATE res_users AS u
           SET action_id = b.action_id
          FROM xtd_dashboard_home_backup AS b
         WHERE u.id = b.id;
        DROP TABLE xtd_dashboard_layout_backup, xtd_dashboard_home_backup;
        """
    )
    env.invalidate_all()


def pre_init_hook(env):
    """El dashboard vivía dentro del tema.

    En las bases que ya lo tenían, sus registros (bloques, diseños, menú,
    acción, permisos, campos) pasan a este módulo antes de cargar sus datos.
    Sin esto se crearían duplicados y el tema borraría los originales, junto
    con los diseños guardados por los usuarios.
    """
    env.cr.execute(
        "SELECT 1 FROM ir_model_data WHERE module = %s AND name = 'action_xtd_dashboard'",
        (OLD_MODULE,),
    )
    if not env.cr.fetchone():
        return  # instalación nueva
    _remove_obsolete_blocks(env.cr)
    _backup_user_choices(env.cr)
    env.cr.execute(
        """
        UPDATE ir_model_data
           SET module = %s
         WHERE module = %s
           AND (model IN ('xtd.dashboard.block', 'xtd.dashboard.layout')
                OR name ~ 'xtd_dashboard|xtd_use_custom_dashboard')
        """,
        (NEW_MODULE, OLD_MODULE),
    )
    for table in ("ir_model_constraint", "ir_model_relation"):
        env.cr.execute(
            f"""
            UPDATE {table} AS t
               SET module = new.id
              FROM ir_module_module AS old, ir_module_module AS new, ir_model AS m
             WHERE old.name = %s AND new.name = %s
               AND t.module = old.id AND t.model = m.id
               AND m.model LIKE 'xtd.dashboard.%%'
            """,
            (OLD_MODULE, NEW_MODULE),
        )
