"""Browser test: the button of the chat opens the preview and sends it."""

import shutil

from odoo.tests import HttpCase, tagged
from odoo.tests.common import new_test_user

from .test_chat_card_tour import AI_GROUPS

TOUR = """
const wait = async (check, what, ms = 20000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
        const found = check();
        if (found) { return found; }
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error("timeout waiting for " + what);
};
const $ = (selector) => document.querySelector(selector);
(async () => {
    (await wait(() => $(".o_main_navbar .o_xtd_ai_toggle"), "systray")).click();
    // the icon starts a new conversation: go back to the previous one
    (await wait(() => $(".o_xtd_ai_banner_link"), "banner")).click();
    (await wait(() => $(".o_xtd_ai_feedback_link"), "link under the answer")).click();
    await wait(() => $(".modal .o_xtd_ai_feedback_form"), "dialog from the answer");
    $(".modal .btn-close").click();
    await wait(() => !$(".modal"), "dialog closed");
    $(".o_xtd_ai_window .o_xtd_ai_menu_toggle").click();
    (await wait(() => $(".o_xtd_ai_feedback_item"), "menu item")).click();
    const form = await wait(() => $(".modal .o_xtd_ai_feedback_form"), "dialog");
    await wait(() => form.querySelectorAll(".o_data_row").length === 2, "messages");
    const rect = form.getBoundingClientRect();
    const top = document.elementFromPoint(rect.left + rect.width / 2, rect.top + 40);
    if (!top || !top.closest(".modal")) {
        throw new Error("the chat window covers the dialog");
    }
    const area = form.querySelector("[name=suggestion] textarea");
    area.value = "Debería fusionar contactos";
    area.dispatchEvent(new Event("input", {bubbles: true}));
    area.dispatchEvent(new Event("change", {bubbles: true}));
    if (!form.textContent.includes("Xtendoo usa la IA de Anthropic")) {
        throw new Error("the consent text is not shown");
    }
    form.querySelector("[name=consent] input").click();
    $(".modal footer [name=action_send]").click();
    await wait(() => $(".o_notification"), "notification");
    await wait(() => !$(".modal"), "dialog closed after sending");
    console.log("test successful");
})().catch((error) => console.error("TOUR FAILED: " + error.message));
"""


@tagged("post_install", "-at_install")
class TestFeedbackTour(HttpCase):
    def test_send_from_the_chat(self):
        if not (shutil.which("chromium") or shutil.which("google-chrome")):
            self.skipTest("no Chrome/Chromium to run browser_js")
        user = new_test_user(self.env, "xtd_ai_tour", groups=AI_GROUPS)
        self.env["ir.config_parameter"].sudo().set_param(
            "xtd_ai.feedback_enabled", "True"
        )
        conversation = self.env["xtd.ai.conversation"].with_user(user)._xtd_ai_open()
        run, _token = conversation._xtd_ai_start_run("fusiona dos contactos")
        run.sudo()._xtd_ai_finish("done")
        self.env["xtd.ai.message"].sudo().create(
            {
                "conversation_id": conversation.id,
                "role": "assistant",
                "body": "No puedo",
                "run_id": run.id,
            }
        )
        self.browser_js(
            "/odoo",
            TOUR,
            "odoo.isReady",
            login="xtd_ai_tour",
            timeout=120,
            success_signal="test successful",
        )
        feedback = self.env["xtd.ai.feedback"].search([("user_id", "=", user.id)])
        self.assertEqual(feedback.suggestion, "Debería fusionar contactos")
        self.assertTrue(feedback.consent_date)
