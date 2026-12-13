from __future__ import annotations

import json
import pathlib
import unittest

from cima_ve.services.commissions_service import classify_commission_notes
from cima_ve.services.delivery_note_service import (
    DEFAULT_COMMISSION_RULES,
    build_delivery_note_document_html,
    compute_margin_commission,
    parse_commission_rules,
    parse_service_parts_input,
    resolve_commission_basis,
    resolve_commission_rule,
    summarize_delivery_notes,
)


class TechnicalServicePartsAndMarginTests(unittest.TestCase):
    def test_margin_commission_exact_alexander_example(self):
        """$25 service - $9 external screen = $16 margin -> 50% = $8.00 technician commission."""
        res = compute_margin_commission(25.0, 9.0, 50.0, basis="margin")
        self.assertEqual(res["net_sale_amount"], 25.0)
        self.assertEqual(res["total_cost"], 9.0)
        self.assertEqual(res["margin_amount"], 16.0)
        self.assertEqual(res["commission_basis"], "margin")
        self.assertEqual(res["commission_base_amount"], 16.0)
        self.assertEqual(res["commission_amount"], 8.0)

    def test_margin_commission_never_negative_when_parts_exceed_sale(self):
        res = compute_margin_commission(20.0, 28.0, 50.0, basis="margin")
        self.assertEqual(res["margin_amount"], -8.0)
        self.assertEqual(res["commission_base_amount"], 0.0)
        self.assertEqual(res["commission_amount"], 0.0)

    def test_sale_commission_unchanged_for_regular_channels(self):
        res = compute_margin_commission(100.0, 40.0, 8.0, basis="sale")
        self.assertEqual(res["margin_amount"], 60.0)
        self.assertEqual(res["commission_basis"], "sale")
        self.assertEqual(res["commission_base_amount"], 100.0)
        self.assertEqual(res["commission_amount"], 8.0)

    def test_default_rules_include_servicio_tecnico_margin(self):
        rule = resolve_commission_rule("Servicio Técnico 50% (Margen)", DEFAULT_COMMISSION_RULES)
        self.assertIsNotNone(rule)
        self.assertEqual(rule["channel"], "Servicio Técnico")
        self.assertEqual(rule["percentage"], 50.0)
        self.assertEqual(resolve_commission_basis(rule), "margin")

        parsed = parse_commission_rules(
            json.dumps(
                [
                    {"label": "Detal 8%", "channel": "Detal", "percentage": 8},
                    {"label": "Servicio Técnico 45% (Margen)", "channel": "Servicio Técnico", "percentage": 45},
                ]
            )
        )
        self.assertEqual(parsed[0]["basis"], "sale")
        self.assertEqual(parsed[1]["basis"], "margin")

    def test_parse_service_parts_input_validation_and_merging(self):
        cleaned = parse_service_parts_input(
            internal_parts=[
                {"item_code": "PAN-LCD-006", "qty": 1},
                {"item_code": "PAN-LCD-006", "qty": 1},
                {"item_code": "BAT-IPH-11", "qty": 1},
            ],
            external_cost="9.50",
            external_detail="  Tapa trasera iPhone 13 - Proveedor Centro  ",
        )
        self.assertTrue(cleaned["has_parts"])
        self.assertEqual(
            cleaned["internal_parts"],
            [{"item_code": "PAN-LCD-006", "qty": 2.0}, {"item_code": "BAT-IPH-11", "qty": 1.0}],
        )
        self.assertEqual(cleaned["external_cost"], 9.5)
        self.assertEqual(cleaned["external_detail"], "Tapa trasera iPhone 13 - Proveedor Centro")

        # External cost > 0 without detail must fail
        with self.assertRaises(ValueError):
            parse_service_parts_input([], external_cost=9.0, external_detail="   ")

        # Negative external cost must fail
        with self.assertRaises(ValueError):
            parse_service_parts_input([], external_cost=-5.0, external_detail="Algo")

        # Empty input is valid
        empty = parse_service_parts_input(None, 0, "")
        self.assertFalse(empty["has_parts"])
        self.assertEqual(empty["internal_parts"], [])
        self.assertEqual(empty["external_cost"], 0.0)

    def test_summarize_and_classify_preserve_service_parts_and_margin(self):
        raw_note = {
            "name": "MAT-DN-2026-09999",
            "docstatus": 1,
            "posting_date": "2026-12-13",
            "customer": "Cliente Demo",
            "customer_name": "Cliente Demo",
            "currency": "USD",
            "net_total": 25.0,
            "grand_total": 25.0,
            "ve_ne_estado": "Pagada",
            "ve_ne_fecha_resolucion": "2026-12-13 15:00:00",
            "ve_ne_metodo_pago": "Efectivo USD",
            "ve_ne_monto_total": 25.0,
            "ve_ne_monto_pagado": 25.0,
            "ve_ne_saldo_pendiente": 0.0,
            "seller_user": "tecnico@cima.com",
            "seller_name": "Técnico CIMA",
            "canal_venta": "Servicio Técnico",
            "ve_ne_comision_opcion": "Servicio Técnico 50% (Margen)",
            "ve_ne_comision_pct": 50.0,
            "ve_ne_comision_base": "margin",
            "ve_ne_costo_total": 9.0,
            "ve_ne_margen_ganancia": 16.0,
            "ve_ne_comision_monto": 8.0,
            "ve_ne_repuesto_externo_monto": 9.0,
            "ve_ne_repuesto_externo_detalle": "Pantalla Samsung A15 - Proveedor X",
            "ve_ne_repuestos_inventario_costo": 0.0,
            "ve_ne_repuestos_inventario_detalle": "",
            "ve_ne_repuestos_stock_entry": "",
        }
        summarized = summarize_delivery_notes([raw_note])
        note = summarized["notes"][0]
        self.assertEqual(note["commission_basis"], "margin")
        self.assertEqual(note["external_part_cost"], 9.0)
        self.assertEqual(note["external_part_detail"], "Pantalla Samsung A15 - Proveedor X")
        self.assertEqual(note["service_parts_total_cost"], 9.0)
        self.assertTrue(note["has_service_parts"])
        self.assertEqual(note["margin_amount"], 16.0)
        self.assertEqual(note["commission_amount"], 8.0)

        classified = classify_commission_notes(summarized["notes"], settled_dn_names=set())
        self.assertEqual(len(classified["payable_by_seller"]), 1)
        seller_notes = classified["payable_by_seller"][0]["notes"]
        self.assertEqual(len(seller_notes), 1)
        row = seller_notes[0]
        self.assertEqual(row["commission_basis"], "margin")
        self.assertEqual(row["service_parts_total_cost"], 9.0)
        self.assertEqual(row["margin_amount_usd"], 16.0)
        self.assertEqual(row["commission_usd_total"], 8.0)

    def test_client_delivery_note_pdf_hides_internal_parts_and_external_cost(self):
        html = build_delivery_note_document_html(
            customer_info={"customer_name": "Juan Pérez", "rif_cedula": "V12345678"},
            notes=[
                {
                    "name": "MAT-DN-2026-09999",
                    "posting_date": "2026-12-13",
                    "ve_ne_fecha_vencimiento": "2026-12-13",
                    "ve_ne_estado": "Pendiente",
                    "total_to_pay": 25.0,
                    "grand_total": 25.0,
                    "amount": 25.0,
                    "paid_amount": 0.0,
                    "remaining_amount": 25.0,
                    "ve_ne_repuesto_externo_monto": 9.0,
                    "ve_ne_repuesto_externo_detalle": "Pantalla secreta Proveedor X",
                    "ve_ne_repuestos_inventario_detalle": "PAN-LCD-006 x1 ($6.00)",
                    "items": [
                        {
                            "item_code": "SERV-REP-PANT",
                            "item_name": "Reparación de pantalla",
                            "qty": 1,
                            "price_list_rate": 25.0,
                            "discount_percentage": 0.0,
                            "rate": 25.0,
                            "amount": 25.0,
                        }
                    ],
                }
            ],
            bs_rate=0.0,
        )
        self.assertIn("Reparación de pantalla", html)
        self.assertIn("$25.00", html)
        self.assertNotIn("Pantalla secreta Proveedor X", html)
        self.assertNotIn("PAN-LCD-006", html)
        self.assertNotIn("$9.00", html)

    def test_custom_fields_fixture_contains_service_parts_fields(self):
        fixture_path = pathlib.Path(__file__).resolve().parents[1] / "cima_ve" / "fixtures" / "custom_field.json"
        fields = json.loads(fixture_path.read_text(encoding="utf-8"))
        names = {f["name"] for f in fields}
        for expected in (
            "Delivery Note-ve_ne_comision_base",
            "Delivery Note-ve_ne_repuesto_externo_monto",
            "Delivery Note-ve_ne_repuesto_externo_detalle",
            "Delivery Note-ve_ne_repuestos_inventario_costo",
            "Delivery Note-ve_ne_repuestos_inventario_detalle",
            "Delivery Note-ve_ne_repuestos_stock_entry",
        ):
            self.assertIn(expected, names)

    def test_technician_parts_endpoint_and_ui_never_expose_internal_purchase_cost(self):
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        dn_src = (repo_root / "cima_ve" / "api" / "delivery_notes.py").read_text(encoding="utf-8")
        # Extract search_service_parts function body
        start = dn_src.index("def search_service_parts(")
        end = dn_src.index("def _validate_service_internal_parts_stock(")
        search_fn = dn_src[start:end]
        self.assertNotIn("valuation_rate", search_fn)
        self.assertNotIn("last_purchase_rate", search_fn)
        self.assertNotIn("unit_cost", search_fn)
        self.assertIn("unit_price", search_fn)
        self.assertIn("_resolve_service_parts_selling_prices", search_fn)

        vr_js = (repo_root / "cima_ve" / "cima_ve" / "page" / "venta_rapida" / "venta_rapida.js").read_text(encoding="utf-8")
        self.assertNotIn("unit_cost", vr_js)
        self.assertNotIn("Costo est.:", vr_js)
        self.assertIn("unit_price", vr_js)
        self.assertIn("Precio: $", vr_js)


if __name__ == "__main__":
    unittest.main()
