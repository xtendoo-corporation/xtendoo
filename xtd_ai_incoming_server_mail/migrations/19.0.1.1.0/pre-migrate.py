"""Adopt a job function created by hand (Settings > Job Functions) before the
module declared it: without this, loading the data record breaks the update on
the unique name of ``queue.job.function``."""

XMLID = "job_function_xtd_ai_incoming_run"
NAME = "<fetchmail.server>._xtd_ai_incoming_run"


def migrate(cr, version):
    cr.execute(
        "SELECT 1 FROM ir_model_data WHERE module = %s AND name = %s",
        ("xtd_ai_incoming_server_mail", XMLID),
    )
    if cr.fetchone():
        return
    cr.execute("SELECT id FROM queue_job_function WHERE name = %s", (NAME,))
    row = cr.fetchone()
    if row:
        cr.execute(
            """INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
               VALUES (%s, %s, 'queue.job.function', %s, false)""",
            ("xtd_ai_incoming_server_mail", XMLID, row[0]),
        )
