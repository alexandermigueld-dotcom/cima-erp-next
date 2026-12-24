from __future__ import annotations

import json
import pathlib
import unittest

from cima_ve.services.credit_reminders_service import (
    DEFAULT_CREDIT_REMINDER_OFFSETS,
    build_credit_due_reminder_payload,
    classify_due_reminder_milestone,
    normalize_whatsapp_phone,
    parse_reminder_offsets,
    record_sent_reminder,
    select_notes_for_credit_reminders,
)


class CreditRemindersServiceTests(unittest.TestCase):
    def test_default_offsets_match_exact_schedule(self) -> None:
        self.assertEqual(DEFAULT_CREDIT_REMINDER_OFFSETS, (-5, -2, -1, 0, 3, 5))
        self.assertEqual(parse_reminder_offsets("-5, -2, -1, 0, 3, 5"), [-5, -2, -1, 0, 3, 5])
        self.assertEqual(parse_reminder_offsets(""), [-5, -2, -1, 0, 3, 5])

    def test_all_six_milestones_fire_and_other_days_do_not(self) -> None:
        due = "2026-12-20"
        expected_hits = {
            "2026-12-15": ("-5", "preventivo"),
            "2026-12-18": ("-2", "preventivo"),
            "2026-12-19": ("-1", "preventivo"),
            "2026-12-20": ("0", "hoy"),
            "2026-12-23": ("+3", "vencido"),
            "2026-12-25": ("+5", "vencido"),
        }
        for ref_day, (exp_key, exp_tone) in expected_hits.items():
            m = classify_due_reminder_milestone(due, ref_day)
            self.assertIsNotNone(m, f"Expected hit on {ref_day}")
            self.assertEqual(m["milestone_key"], exp_key)
            self.assertEqual(m["tone"], exp_tone)

        non_hit_days = [
            "2026-12-14",
            "2026-12-16",
            "2026-12-17",
            "2026-12-21",
            "2026-12-22",
            "2026-12-24",
            "2026-12-26",
        ]
        for ref_day in non_hit_days:
            self.assertIsNone(classify_due_reminder_milestone(due, ref_day), f"Should NOT hit on {ref_day}")

    def test_selection_respects_idempotency_excludes_internal_and_paid_notes(self) -> None:
        _, already_logged_minus2 = record_sent_reminder(
            "",
            "-2",
            sent_at="2026-12-24 09:00:00",
            email_sent=True,
            whatsapp_sent=True,
        )
        notes = [
            # Vence 26/12 -> hoy 24/12 es -2 días -> DEBE entrar (saldo parcial $60)
            {
                "name": "MAT-DN-1",
                "docstatus": 1,
                "posting_date": "2026-12-10",
                "ve_ne_estado": "Pago Parcial",
                "ve_ne_fecha_vencimiento": "2026-12-26",
                "customer": "ZONA-APPLE",
                "customer_name": "Zona Apple",
                "grand_total": 100.0,
                "ve_ne_monto_total": 100.0,
                "ve_ne_monto_pagado": 40.0,
                "ve_ne_saldo_pendiente": 60.0,
            },
            # Mismo hito -2 pero YA ENVIADO -> NO debe repetirse
            {
                "name": "MAT-DN-2",
                "docstatus": 1,
                "posting_date": "2026-12-10",
                "ve_ne_estado": "Pendiente",
                "ve_ne_fecha_vencimiento": "2026-12-26",
                "customer": "CLI-2",
                "customer_name": "Cliente Repetido",
                "grand_total": 50.0,
                "ve_ne_recordatorios_enviados": already_logged_minus2,
            },
            # Vence 29/12 -> hoy 24/12 es -5 días -> DEBE entrar
            {
                "name": "MAT-DN-3",
                "docstatus": 1,
                "posting_date": "2026-12-22",
                "ve_ne_estado": "Pendiente",
                "ve_ne_fecha_vencimiento": "2026-12-29",
                "customer": "AG-LUB",
                "customer_name": "AG Lubricauchos C.A",
                "grand_total": 25.0,
            },
            # Venció el 19/12 -> hoy 24/12 es +5 días vencida -> DEBE entrar
            {
                "name": "MAT-DN-4",
                "docstatus": 1,
                "posting_date": "2026-12-12",
                "ve_ne_estado": "Pendiente",
                "ve_ne_fecha_vencimiento": "2026-12-19",
                "customer": "CLI-VENC",
                "customer_name": "Cliente Moroso",
                "grand_total": 80.0,
            },
            # Consumo interno -> DEBE excluirse
            {
                "name": "MAT-DN-5",
                "docstatus": 1,
                "posting_date": "2026-12-21",
                "ve_ne_estado": "Pendiente",
                "ve_ne_fecha_vencimiento": "2026-12-26",
                "customer": "Consumo Interno (Rey Rebolledo)",
                "customer_name": "Consumo Interno (Rey Rebolledo)",
                "grand_total": 10.0,
            },
            # Cliente staff vinculado -> DEBE excluirse
            {
                "name": "MAT-DN-6",
                "docstatus": 1,
                "posting_date": "2026-12-21",
                "ve_ne_estado": "Pendiente",
                "ve_ne_fecha_vencimiento": "2026-12-26",
                "customer": "Daniela Sánchez",
                "customer_name": "Daniela Sánchez",
                "grand_total": 10.0,
            },
            # Pagada -> DEBE excluirse
            {
                "name": "MAT-DN-7",
                "docstatus": 1,
                "posting_date": "2026-12-21",
                "ve_ne_estado": "Pagada",
                "ve_ne_fecha_vencimiento": "2026-12-26",
                "customer": "CLI-OK",
                "customer_name": "Ya Pagó",
                "grand_total": 100.0,
                "ve_ne_monto_pagado": 100.0,
                "ve_ne_saldo_pendiente": 0.0,
            },
        ]

        selected = select_notes_for_credit_reminders(
            notes,
            reference_date="2026-12-24",
            staff_customers={"Daniela Sánchez"},
        )
        by_dn = {s["delivery_note"]: s for s in selected}
        self.assertEqual(set(by_dn.keys()), {"MAT-DN-1", "MAT-DN-3", "MAT-DN-4"})
        self.assertEqual(by_dn["MAT-DN-1"]["remaining_usd"], 60.0)
        self.assertEqual(by_dn["MAT-DN-1"]["milestone"]["milestone_key"], "-2")
        self.assertEqual(by_dn["MAT-DN-3"]["milestone"]["milestone_key"], "-5")
        self.assertEqual(by_dn["MAT-DN-4"]["milestone"]["milestone_key"], "+5")

    def test_phone_normalization_and_message_payload(self) -> None:
        self.assertEqual(normalize_whatsapp_phone("0414-358-4119"), "+584143584119")
        self.assertEqual(normalize_whatsapp_phone("4243472198"), "+584243472198")
        self.assertEqual(normalize_whatsapp_phone("+58 412 111 2233"), "+584121112233")

        payload = build_credit_due_reminder_payload(
            delivery_note="MAT-DN-2026-00165",
            customer_name="AG Lubricauchos C.A",
            posting_date="2026-12-22",
            due_date="2026-12-29",
            total_usd=100.0,
            paid_usd=25.0,
            remaining_usd=75.0,
            offset_days=-5,
            bs_rate=1100.0,
            customer_phone="04141234567",
            payment_info={"pago_movil_info": "0177\n04143584119\n25266688", "binance_pay_info": "alexandermigueld@gmail.com"},
        )
        self.assertIn("vence en 5 días", payload["subject"])
        self.assertIn("MAT-DN-2026-00165", payload["whatsapp_text"])
        self.assertIn("$75.00", payload["whatsapp_text"])
        self.assertIn("Bs. 82,500.00", payload["whatsapp_text"])
        self.assertIn("0177 · 04143584119 · 25266688", payload["whatsapp_text"])
        self.assertTrue(payload["whatsapp_url"].startswith("https://wa.me/584141234567?text="))
        self.assertIn("Saldo pendiente", payload["html"])

        overdue_payload = build_credit_due_reminder_payload(
            delivery_note="MAT-DN-2026-00150",
            customer_name="Cliente Demo",
            posting_date="2026-12-10",
            due_date="2026-12-19",
            total_usd=24.0,
            paid_usd=0.0,
            remaining_usd=24.0,
            offset_days=5,
        )
        self.assertEqual(overdue_payload["tone"], "vencido")
        self.assertIn("vencida hace 5 días", overdue_payload["subject"])

    def test_hooks_settings_fixture_and_ui_wiring(self) -> None:
        root = pathlib.Path(__file__).resolve().parent.parent
        hooks_txt = (root / "cima_ve" / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("cima_ve.tasks.send_daily_credit_due_reminders", hooks_txt)

        settings_json = json.loads(
            (root / "cima_ve" / "cima_ve" / "doctype" / "cima_ve_settings" / "cima_ve_settings.json").read_text(encoding="utf-8")
        )
        fnames = {f["fieldname"] for f in settings_json["fields"]}
        self.assertTrue(
            {
                "credit_due_reminders_enabled",
                "credit_due_reminder_days",
                "credit_due_reminder_send_whatsapp",
                "credit_due_reminder_send_email",
            }.issubset(fnames)
        )

        cf_json = json.loads((root / "cima_ve" / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
        self.assertIn("Delivery Note-ve_ne_recordatorios_enviados", {f["name"] for f in cf_json})

        ne_js = (root / "cima_ve" / "cima_ve" / "page" / "notas_entrega" / "notas_entrega.js").read_text(encoding="utf-8")
        self.assertIn("data-remind-dn", ne_js)
        self.assertIn("send_credit_due_reminder_manual", ne_js)


if __name__ == "__main__":
    unittest.main()
