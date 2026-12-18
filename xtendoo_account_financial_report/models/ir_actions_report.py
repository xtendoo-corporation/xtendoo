import re

from markupsafe import Markup

from odoo import api, models

# Blocks whose content is whitespace-sensitive or not HTML at all.
_RAW_BLOCKS = re.compile(
    r"(<(script|style|pre|textarea)\b.*?</\2>)", re.IGNORECASE | re.DOTALL
)
_WHITESPACE = re.compile(r"\s{2,}")


def minify_html(html):
    """Collapse runs of whitespace to one space outside script/style/pre blocks.

    The QWeb templates of the OCA reports are heavily indented: about half of
    the page is whitespace. A single space is kept (never removed), so the
    spacing between inline elements does not change.
    """
    parts = _RAW_BLOCKS.split(html)
    # re.split returns [text, block, tag, text, block, tag, ...]
    for index in range(0, len(parts), 3):
        parts[index] = _WHITESPACE.sub(" ", parts[index])
    return "".join(parts[i] for i in range(len(parts)) if i % 3 != 2)


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    @api.model
    def _render_qweb_html(self, report_ref, docids, data=None):
        html, report_format = super()._render_qweb_html(
            report_ref, docids, data=data
        )
        report = self._get_report(report_ref)
        on_screen = (data or {}).get("report_type", "html") == "html"
        if on_screen and report.report_name.startswith("account_financial_report."):
            was_bytes = isinstance(html, bytes)
            text = html.decode() if was_bytes else str(html)
            text = minify_html(text)
            html = text.encode() if was_bytes else Markup(text)
        return html, report_format
