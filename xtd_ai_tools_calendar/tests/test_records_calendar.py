from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import new_test_user

from odoo.addons.xtd_ai.tests.common import AI_GROUPS
from odoo.addons.xtd_ai.tests.common_records import XtdAiRecordsCase

MODEL = "calendar.event"


@tagged("post_install", "-at_install")
class TestRecordsCalendar(XtdAiRecordsCase):
    """Write whitelist: own calendar events (calendar.event)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.organizer = new_test_user(env, "xtd_wr_cal", groups=AI_GROUPS)
        cls.colleague = new_test_user(env, "xtd_wr_cal2", groups=AI_GROUPS)
        cls.guest = env["res.partner"].create(
            {"name": "Invitado Externo SL", "email": "invitado@example.com"}
        )
        cls.organizer.tz = "Europe/Madrid"

    def setUp(self):
        super().setUp()
        self.set_confirm(self.organizer, False)
        self.set_profile("balanced")

    def event(self, user=None, **vals):
        user = user or self.organizer
        return (
            self.env[MODEL]
            .with_user(user)
            .with_context(no_mail_to_attendees=True)
            .create(
                {
                    "name": "Reunión base",
                    "start": "2030-04-01 08:00:00",
                    "stop": "2030-04-01 09:00:00",
                    **vals,
                }
            )
        )

    # -- create ------------------------------------------------------------
    def test_create_own_event_n1_with_user_timezone_and_undo(self):
        res = self.create_rec(
            self.organizer,
            MODEL,
            [
                ("name", "Revisión semanal"),
                ("start", "2030-04-02 10:00"),
                ("stop", "2030-04-02 11:30"),
                ("location", "Sala 2"),
                ("description", "Orden del día"),
            ],
        )
        self.assertEqual(res["status"], "ok", res)
        event = self.env[MODEL].browse(res["data"]["id"])
        self.assertEqual(event.user_id, self.organizer)
        # 10:00 in Madrid (CEST, UTC+2) is 08:00 UTC
        self.assertEqual(event.start.hour, 8)
        self.assertEqual(event.stop.hour, 9)
        self.assertEqual(event.stop.minute, 30)
        self.assertEqual(event.partner_ids, self.organizer.partner_id)
        undo = self.env["xtd.ai.undo"].with_user(self.organizer)
        self.assertEqual(undo._xtd_ai_undo_state(MODEL, event.id), "available")
        self.assertTrue(undo._xtd_ai_undo(MODEL, event.id)["undone"])
        self.assertFalse(event.exists())

    def test_create_cannot_assign_another_organizer(self):
        res = self.create_rec(
            self.organizer,
            MODEL,
            [
                ("name", "Ajeno"),
                ("start", "2030-04-02 10:00"),
                ("user_id", self.colleague.id),
            ],
        )
        self.assert_error(res, "forbidden")

    def test_create_with_guests_is_a_card_in_every_profile(self):
        values = [
            ("name", "Con invitado"),
            ("start", "2030-04-03 09:00"),
            ("partner_ids", "Invitado Externo SL"),
        ]
        res = self.create_rec(self.organizer, MODEL, values)
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertFalse(self.env[MODEL].search([("name", "=", "Con invitado")]))
        lines = " ".join(str(line) for line in self.preview(res)["lines"])
        self.assertIn("Invitado Externo SL", lines)
        preview = str(self.preview(res))
        self.assertIn("No se les envía ningún correo", preview)
        self.assertNotIn("avisará por correo", preview)
        # a card in every profile
        for profile in ("prudent", "agile"):
            self.set_profile(profile)
            res = self.create_rec(self.organizer, MODEL, values)
            self.assertEqual(res["status"], "pending_confirmation", (profile, res))

    def test_confirmed_card_creates_event_with_guest(self):
        res = self.create_rec(
            self.organizer,
            MODEL,
            [
                ("name", "Con invitado ok"),
                ("start", "2030-04-03 09:00"),
                ("partner_ids", "Invitado Externo SL"),
            ],
        )
        out = self.confirm(self.organizer, res)
        event = self.env[MODEL].search([("name", "=", "Con invitado ok")])
        self.assertTrue(event, out)
        self.assertEqual(event.partner_ids, self.guest | self.organizer.partner_id)
        # the agent never sends the invitation email
        self.assertFalse(
            self.env["mail.mail"].search(
                [("email_to", "ilike", "invitado@example.com")]
            )
        )
        self.assertFalse(
            self.env["mail.message"].search(
                [("partner_ids", "in", self.guest.ids), ("model", "=", MODEL)]
            )
        )
        # guests are on the event: undo is not offered
        undo = self.env["xtd.ai.undo"].with_user(self.organizer)
        self.assertIsNone(undo._xtd_ai_undo_state(MODEL, event.id))

    def test_create_validations(self):
        res = self.create_rec(self.organizer, MODEL, [("start", "2030-04-03 09:00")])
        self.assert_error(res, "validation")
        res = self.create_rec(self.organizer, MODEL, [("name", "Sin inicio")])
        self.assert_error(res, "validation")
        res = self.create_rec(
            self.organizer,
            MODEL,
            [
                ("name", "Al revés"),
                ("start", "2030-04-03 12:00"),
                ("stop", "2030-04-03 10:00"),
            ],
        )
        self.assert_error(res, "validation")
        res = self.create_rec(
            self.organizer, MODEL, [("name", "Mal"), ("start", "mañana a las 10")]
        )
        self.assert_error(res, "validation")

    def test_create_recurrence_and_internals_are_forbidden(self):
        for field, value in (
            ("recurrency", "si"),
            ("rrule", "FREQ=DAILY"),
            ("attendee_ids", "1"),
            ("alarm_ids", "1"),
            ("privacy", "private"),
            ("videocall_location", "https://x.example"),
        ):
            res = self.create_rec(
                self.organizer,
                MODEL,
                [("name", "X"), ("start", "2030-04-03 09:00"), (field, value)],
            )
            self.assert_error(res, "forbidden")

    # -- update ------------------------------------------------------------
    def test_update_own_event_without_guests_is_n1(self):
        event = self.event()
        res = self.update_rec(
            self.organizer,
            MODEL,
            event,
            [
                ("name", "Reunión movida"),
                ("start", "2030-04-01 09:00"),
                ("location", "Sala 5"),
            ],
        )
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual(event.name, "Reunión movida")
        self.assertEqual(event.location, "Sala 5")
        self.assertIn("undo_edit", res["records"][0])

    def test_update_event_with_guests_is_a_card(self):
        event = self.event(partner_ids=[(4, self.guest.id)])
        res = self.update_rec(
            self.organizer,
            MODEL,
            event,
            [("start", "2030-04-01 11:00"), ("stop", "2030-04-01 12:00")],
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertEqual(event.start.hour, 8)  # unchanged until confirmed
        # a note changes nothing the guests see: stays N1
        res = self.update_rec(
            self.organizer, MODEL, event, [("description", "Nueva nota")]
        )
        self.assertEqual(res["status"], "ok", res)
        # undoing a time change would notify the guests again: refused
        res = self.update_rec(
            self.organizer, MODEL, event, [("description", "Otra nota")]
        )
        undo = self.env["xtd.ai.undo"].with_user(self.organizer)
        reason = undo._xtd_ai_undo_edit_reason(
            MODEL, event.id, res["records"][0]["undo_edit"]
        )
        self.assertTrue(reason)

    def test_update_adding_guests_is_a_card(self):
        event = self.event()
        res = self.update_rec(
            self.organizer, MODEL, event, [("partner_ids", "+Invitado Externo SL")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)
        self.assertNotIn(self.guest, event.partner_ids)
        self.set_profile("prudent")
        res = self.update_rec(
            self.organizer, MODEL, event, [("partner_ids", "+Invitado Externo SL")]
        )
        self.assertEqual(res["status"], "pending_confirmation", res)

    def test_guests_are_refused_when_the_calendar_is_synced(self):
        """Google and Outlook email the guests on their own."""
        registry = type(self.env["xtd.ai.record.registry"])
        with patch.object(registry, "_xtd_ai_calendar_synced", lambda self: True):
            res = self.create_rec(
                self.organizer,
                MODEL,
                [
                    ("name", "Sincronizado"),
                    ("start", "2030-04-03 09:00"),
                    ("partner_ids", "Invitado Externo SL"),
                ],
            )
            self.assert_error(res, "forbidden")
            # without guests nobody is emailed
            res = self.create_rec(
                self.organizer,
                MODEL,
                [("name", "Solo mío"), ("start", "2030-04-03 09:00")],
            )
            self.assertEqual(res["status"], "ok", res)

    def test_update_forbidden_fields(self):
        event = self.event()
        for field, value in (
            ("user_id", self.colleague.id),
            ("recurrency", "si"),
            ("attendee_ids", "1"),
            ("active", "no"),
        ):
            res = self.update_rec(self.organizer, MODEL, event, [(field, value)])
            self.assert_error(res, "forbidden")
        self.assertEqual(event.user_id, self.organizer)

    def test_only_own_events(self):
        event = self.event(user=self.colleague)
        res = self.update_rec(self.organizer, MODEL, event, [("name", "Robado")])
        self.assert_error(res)
        self.assertEqual(event.name, "Reunión base")

    def test_recurrent_events_are_out(self):
        event = self.event(
            recurrency=True, rrule_type="daily", end_type="count", count=3
        )
        res = self.update_rec(self.organizer, MODEL, event, [("name", "Serie")])
        self.assert_error(res)
        self.assertEqual(event.name, "Reunión base")

    def test_stop_before_start_on_update(self):
        event = self.event()
        res = self.update_rec(
            self.organizer, MODEL, event, [("stop", "2030-04-01 07:00")]
        )
        self.assert_error(res, "validation")
