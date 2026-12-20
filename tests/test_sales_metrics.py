import json
import pathlib
import unittest

from cima_ve.services.sales_metrics_service import (
    compute_sales_metrics,
    compute_separated_sales_and_collections_metrics,
)


class SalesMetricsServiceTests(unittest.TestCase):
    def test_empty_invoices(self) -> None:
        res = compute_sales_metrics([])
        self.assertEqual(res["summary"]["total_sales"], 0.0)
        self.assertEqual(res["summary"]["invoice_count"], 0)
        self.assertEqual(res["summary"]["unique_sellers"], 0)
        self.assertEqual(res["by_user"], [])

    def test_compute_sales_metrics_splits_by_user_and_calculates_kpis(self) -> None:
        invoices = [
            {
                "name": "SINV-0001",
                "posting_date": "2026-11-14",
                "seller_user": "ana@cima.ve",
                "seller_name": "Ana Gómez",
                "customer": "CUST-1",
                "customer_name": "Cliente Uno",
                "canal_venta": "Detal",
                "grand_total": 300.0,
                "net_total": 250.0,
                "total_taxes_and_charges": 50.0,
                "ve_igtf_amount": 9.0,
                "paid_amount": 300.0,
                "outstanding_amount": 0.0,
                "ve_fiscal_status": "Timbrada",
                "ve_numero_control": "00-000001",
                "cashea_order_id": "CAS-1",
                "cashea_status": "Aprobada",
                "total_qty": 3,
                "currency": "USD",
            },
            {
                "name": "SINV-0002",
                "posting_date": "2026-11-15",
                "seller_user": "ana@cima.ve",
                "seller_name": "Ana Gómez",
                "customer": "CUST-2",
                "customer_name": "Cliente Dos",
                "canal_venta": "Mayor",
                "grand_total": 100.0,
                "net_total": 86.21,
                "total_taxes_and_charges": 13.79,
                "ve_igtf_amount": 0.0,
                "paid_amount": 50.0,
                "outstanding_amount": 50.0,
                "ve_fiscal_status": "Simulada",
                "ve_numero_control": "00-000002",
                "total_qty": 5,
                "currency": "USD",
            },
            {
                "name": "SINV-0003",
                "posting_date": "2026-11-15",
                "seller_user": "luis@cima.ve",
                "seller_name": "Luis Díaz",
                "customer": "CUST-1",
                "customer_name": "Cliente Uno",
                "canal_venta": "Detal",
                "grand_total": 100.0,
                "net_total": 86.21,
                "total_taxes_and_charges": 13.79,
                "ve_igtf_amount": 0.0,
                "paid_amount": 100.0,
                "outstanding_amount": 0.0,
                "ve_fiscal_status": "Pendiente",
                "total_qty": 2,
                "currency": "USD",
            },
        ]
        items = [
            {"parent": "SINV-0001", "item_code": "TV-55", "item_name": "TV 55", "qty": 2, "amount": 250.0},
            {"parent": "SINV-0002", "item_code": "TV-55", "item_name": "TV 55", "qty": 1, "amount": 86.21},
            {"parent": "SINV-0003", "item_code": "CABLE-1", "item_name": "Cable HDMI", "qty": 2, "amount": 86.21},
        ]

        res = compute_sales_metrics(invoices, items)
        summary = res["summary"]
        self.assertEqual(summary["total_sales"], 500.0)
        self.assertEqual(summary["invoice_count"], 3)
        self.assertEqual(summary["unique_sellers"], 2)
        self.assertEqual(summary["unique_customers"], 2)
        self.assertEqual(summary["total_qty"], 10.0)
        self.assertEqual(summary["paid_amount"], 450.0)
        self.assertEqual(summary["outstanding_amount"], 50.0)
        self.assertEqual(summary["fiscal_stamped_count"], 2)
        self.assertEqual(summary["cashea_count"], 1)
        self.assertEqual(summary["cashea_total"], 300.0)
        self.assertAlmostEqual(summary["avg_ticket"], 166.67, places=2)

        by_user = res["by_user"]
        self.assertEqual(len(by_user), 2)
        self.assertEqual(by_user[0]["user"], "ana@cima.ve")
        self.assertEqual(by_user[0]["total_sales"], 400.0)
        self.assertEqual(by_user[0]["share_pct"], 80.0)
        self.assertEqual(by_user[0]["invoice_count"], 2)
        self.assertEqual(by_user[0]["unique_customers"], 2)
        self.assertEqual(by_user[0]["avg_ticket"], 200.0)

        self.assertEqual(by_user[1]["user"], "luis@cima.ve")
        self.assertEqual(by_user[1]["total_sales"], 100.0)
        self.assertEqual(by_user[1]["share_pct"], 20.0)

        self.assertEqual(res["top_items"][0]["item_code"], "TV-55")
        self.assertEqual(res["top_items"][0]["invoice_count"], 2)
        self.assertEqual(res["top_customers"][0]["customer"], "CUST-1")
        self.assertEqual(res["top_customers"][0]["total_sales"], 400.0)

    def test_metricas_ventas_page_files_valid(self) -> None:
        root = pathlib.Path(__file__).resolve().parent.parent
        page_dir = root / "cima_ve" / "cima_ve" / "page" / "metricas_ventas"
        page_json = json.loads((page_dir / "metricas_ventas.json").read_text(encoding="utf-8"))
        self.assertEqual(page_json["page_name"], "metricas-ventas")
        self.assertEqual(page_json["module"], "Cima VE")
        js_text = (page_dir / "metricas_ventas.js").read_text(encoding="utf-8")
        self.assertIn("cima_ve.api.sales_metrics.get_sales_metrics", js_text)
        self.assertIn("cm-by-user-body", js_text)
        self.assertIn("cm-collections-body", js_text)
        self.assertIn("cm-kpi-cash-grid", js_text)
        self.assertIn("data-filter-method", js_text)
        self.assertIn("data-cima-capture-url", js_text)
        self.assertIn("cm-payment-method-filter", js_text)

    def test_separated_metrics_zero_duplication_prior_period_and_pending(self) -> None:
        notes = [
            # 1. Factura de noviembre/1 dic pagada el 17/12 (caso Rafastore):
            #    DEBE salir SOLO en Ingresos (Cartera anterior), NO en Vendido 14..20/12.
            {
                "name": "MAT-DN-2026-00074",
                "docstatus": 1,
                "posting_date": "2026-12-01",
                "seller_user": "vendedor1@cima.ve",
                "seller_name": "Camila",
                "customer": "RAFASTORE",
                "customer_name": "Rafastore",
                "canal_venta": "Mayor",
                "grand_total": 165.0,
                "net_total": 165.0,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 165.0,
                "ve_ne_monto_pagado": 165.0,
                "ve_ne_saldo_pendiente": 0.0,
                "ve_ne_fecha_resolucion": "2026-12-17 14:10:00",
                "ve_ne_historial_pagos": json.dumps([
                    {
                        "amount": 165.0,
                        "method": "Binance USDT",
                        "reference": "TX-123",
                        "paid_at": "2026-12-17 14:10:00",
                        "payment_entry": "ACC-PAY-2026-00124",
                    }
                ]),
                "total_qty": 10,
                "currency": "USD",
            },
            # 2. Venta emitida esta semana (15/12) y pagada esta semana (15/12)
            {
                "name": "MAT-DN-2026-00140",
                "docstatus": 1,
                "posting_date": "2026-12-15",
                "seller_user": "vendedor1@cima.ve",
                "seller_name": "Camila",
                "customer": "CLI-A",
                "customer_name": "Cliente A",
                "canal_venta": "Detal",
                "grand_total": 120.0,
                "net_total": 120.0,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 120.0,
                "ve_ne_monto_pagado": 120.0,
                "ve_ne_saldo_pendiente": 0.0,
                "ve_ne_fecha_resolucion": "2026-12-15 10:00:00",
                "ve_ne_historial_pagos": json.dumps([
                    {
                        "amount": 120.0,
                        "method": "Efectivo USD",
                        "paid_at": "2026-12-15 10:00:00",
                    }
                ]),
                "total_qty": 4,
                "currency": "USD",
            },
            # 3. Venta emitida esta semana (18/12) todavía PENDIENTE (sin pagos)
            {
                "name": "MAT-DN-2026-00150",
                "docstatus": 1,
                "posting_date": "2026-12-18",
                "seller_user": "vendedor2@cima.ve",
                "seller_name": "Valeria",
                "customer": "CLI-B",
                "customer_name": "Cliente B",
                "canal_venta": "Mayor",
                "grand_total": 200.0,
                "net_total": 200.0,
                "ve_ne_estado": "Pendiente",
                "ve_ne_monto_total": 200.0,
                "ve_ne_monto_pagado": 0.0,
                "ve_ne_saldo_pendiente": 200.0,
                "total_qty": 20,
                "currency": "USD",
            },
            # 4. Venta de noviembre con 2 abonos: uno el 10/12 (fuera) y otro el 16/12 (dentro)
            {
                "name": "MAT-DN-2026-00060",
                "docstatus": 1,
                "posting_date": "2026-11-25",
                "seller_user": "vendedor3@cima.ve",
                "seller_name": "Vendedor Solo Cobranza",
                "customer": "CLI-C",
                "customer_name": "Cliente Noviembre",
                "canal_venta": "Mayor",
                "grand_total": 300.0,
                "net_total": 300.0,
                "ve_ne_estado": "Pago Parcial",
                "ve_ne_monto_total": 300.0,
                "ve_ne_monto_pagado": 250.0,
                "ve_ne_saldo_pendiente": 50.0,
                "ve_ne_fecha_resolucion": "2026-12-16 09:30:00",
                "ve_ne_historial_pagos": json.dumps([
                    {"amount": 100.0, "method": "Zelle", "paid_at": "2026-12-10 11:00:00"},
                    {"amount": 150.0, "method": "Pago Móvil", "paid_at": "2026-12-16 09:30:00"},
                ]),
                "total_qty": 15,
                "currency": "USD",
            },
            # 5. Nota cancelada (debe ignorarse en ambos universos)
            {
                "name": "MAT-DN-2026-00151",
                "docstatus": 1,
                "posting_date": "2026-12-18",
                "seller_user": "vendedor2@cima.ve",
                "seller_name": "Valeria",
                "customer": "CLI-X",
                "customer_name": "Cancelado",
                "grand_total": 999.0,
                "ve_ne_estado": "Cancelada",
                "ve_ne_monto_pagado": 999.0,
                "ve_ne_fecha_resolucion": "2026-12-18 12:00:00",
                "currency": "USD",
            },
        ]
        items = [
            {"parent": "MAT-DN-2026-00074", "item_code": "OLD-ITEM", "item_name": "Viejo", "qty": 10, "amount": 165.0},
            {"parent": "MAT-DN-2026-00140", "item_code": "NEW-1", "item_name": "Nuevo 1", "qty": 4, "amount": 120.0},
            {"parent": "MAT-DN-2026-00150", "item_code": "NEW-2", "item_name": "Nuevo 2", "qty": 20, "amount": 200.0},
        ]

        res = compute_separated_sales_and_collections_metrics(
            notes=notes,
            note_items=items,
            from_date="2026-12-14",
            to_date="2026-12-20",
        )

        # Universo 1: Vendido 14/12..20/12 -> SOLO DN-00140 ($120) + DN-00150 ($200) = $320
        s = res["summary"]
        self.assertEqual(s["invoice_count"], 2)
        self.assertEqual(s["total_sales"], 320.0)
        self.assertEqual(s["paid_amount"], 120.0)
        self.assertEqual(s["outstanding_amount"], 200.0)
        self.assertEqual(round(s["paid_amount"] + s["outstanding_amount"], 2), s["total_sales"])
        emitted_names = {r["name"] for r in res["invoices"]}
        self.assertEqual(emitted_names, {"MAT-DN-2026-00140", "MAT-DN-2026-00150"})
        # Top items excluye OLD-ITEM (emitido el 01/12)
        self.assertNotIn("OLD-ITEM", {i["item_code"] for i in res["top_items"]})

        # Universo 2: Ingresado 14/12..20/12 -> $120 (mismo período) + $165 (Rafastore 01/12) + $150 (abono 16/12 de nota 25/11) = $435
        cs = res["collections_summary"]
        self.assertEqual(cs["total_collected"], 435.0)
        self.assertEqual(cs["collected_same_period"], 120.0)
        self.assertEqual(cs["collected_prior_period"], 315.0)
        self.assertEqual(round(cs["collected_same_period"] + cs["collected_prior_period"], 2), cs["total_collected"])
        self.assertEqual(cs["payment_count"], 3)

        # Verificar etiqueta Cartera anterior en Rafastore
        rafa_cols = [c for c in res["collections"] if c["note_name"] == "MAT-DN-2026-00074"]
        self.assertEqual(len(rafa_cols), 1)
        self.assertEqual(rafa_cols[0]["sale_date"], "2026-12-01")
        self.assertEqual(rafa_cols[0]["paid_date"], "2026-12-17")
        self.assertEqual(rafa_cols[0]["origin_type"], "prior_period")
        self.assertEqual(rafa_cols[0]["origin_label"], "Cartera anterior")
        self.assertEqual(rafa_cols[0]["days_to_pay"], 16)

        # Conciliación exacta por vendedor
        self.assertEqual(round(sum(u["total_sales"] for u in res["by_user"]), 2), s["total_sales"])
        self.assertEqual(round(sum(u["collected_total"] for u in res["by_user"]), 2), cs["total_collected"])
        by_u = {u["user"]: u for u in res["by_user"]}
        # Vendedor 3 no vendió esta semana pero cobró $150 de cartera de noviembre
        self.assertEqual(by_u["vendedor3@cima.ve"]["total_sales"], 0.0)
        self.assertEqual(by_u["vendedor3@cima.ve"]["collected_total"], 150.0)
        self.assertEqual(by_u["vendedor3@cima.ve"]["collected_prior_period"], 150.0)

    def test_separated_metrics_shared_sale_and_user_filter(self) -> None:
        notes = [
            {
                "name": "MAT-DN-2026-00156",
                "docstatus": 1,
                "posting_date": "2026-12-19",
                "seller_user": "valeria@cima.ve",
                "seller_name": "Valeria",
                "co_seller_user": "camila@cima.ve",
                "co_seller_name": "Camila",
                "ve_vendedor_pct": 50.0,
                "customer": "CLI-TIKTOK",
                "customer_name": "Cliente TikTok",
                "canal_venta": "Detal",
                "grand_total": 100.50,
                "net_total": 100.50,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 100.50,
                "ve_ne_monto_pagado": 100.50,
                "ve_ne_saldo_pendiente": 0.0,
                "ve_ne_fecha_resolucion": "2026-12-19 16:00:00",
                "ve_ne_historial_pagos": json.dumps([
                    {"amount": 100.50, "method": "Pago Móvil", "paid_at": "2026-12-19 16:00:00"}
                ]),
                "total_qty": 4,
                "currency": "USD",
            }
        ]

        # Vista global: cuenta la venta UNA vez ($100.50), reparte $50.25 + $50.25 en by_user
        global_res = compute_separated_sales_and_collections_metrics(
            notes=notes, from_date="2026-12-14", to_date="2026-12-20"
        )
        self.assertEqual(global_res["summary"]["total_sales"], 100.50)
        self.assertEqual(global_res["summary"]["invoice_count"], 1)
        self.assertEqual(global_res["collections_summary"]["total_collected"], 100.50)
        by_u = {u["user"]: u for u in global_res["by_user"]}
        self.assertEqual(by_u["valeria@cima.ve"]["total_sales"], 50.25)
        self.assertEqual(by_u["camila@cima.ve"]["total_sales"], 50.25)
        self.assertEqual(by_u["valeria@cima.ve"]["collected_total"], 50.25)
        self.assertEqual(by_u["camila@cima.ve"]["collected_total"], 50.25)

        # Vista filtrada por Camila: muestra su parte exacta ($50.25)
        cam_res = compute_separated_sales_and_collections_metrics(
            notes=notes, from_date="2026-12-14", to_date="2026-12-20", filter_user="camila@cima.ve"
        )
        self.assertEqual(cam_res["summary"]["total_sales"], 50.25)
        self.assertEqual(cam_res["collections_summary"]["total_collected"], 50.25)
        self.assertEqual(cam_res["summary"]["total_qty"], 2.0)

    def test_separated_metrics_legacy_paid_note_without_history_json(self) -> None:
        notes = [
            {
                "name": "MAT-DN-2026-00010",
                "docstatus": 1,
                "posting_date": "2026-10-15",
                "seller_user": "ana@cima.ve",
                "seller_name": "Ana",
                "customer": "CLI-OLD",
                "customer_name": "Cliente Octubre",
                "grand_total": 80.0,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 80.0,
                "ve_ne_monto_pagado": 80.0,
                "ve_ne_fecha_resolucion": "2026-12-18 11:00:00",
                "ve_ne_metodo_pago": "Zelle",
                "ve_ne_historial_pagos": "",
                "currency": "USD",
            }
        ]
        res = compute_separated_sales_and_collections_metrics(
            notes=notes, from_date="2026-12-14", to_date="2026-12-20"
        )
        self.assertEqual(res["summary"]["total_sales"], 0.0)
        self.assertEqual(res["collections_summary"]["total_collected"], 80.0)
        self.assertEqual(res["collections_summary"]["collected_prior_period"], 80.0)
        self.assertEqual(res["collections"][0]["method"], "Zelle")
        self.assertEqual(res["collections"][0]["sale_date"], "2026-10-15")
        self.assertEqual(res["collections"][0]["paid_date"], "2026-12-18")

    def test_separated_metrics_exposes_capture_url_and_capture_counts_by_method(self) -> None:
        notes = [
            {
                "name": "MAT-DN-2026-00200",
                "docstatus": 1,
                "posting_date": "2026-12-18",
                "seller_user": "ana@cima.ve",
                "seller_name": "Ana",
                "customer": "CLI-PM",
                "customer_name": "Cliente PM",
                "grand_total": 100.0,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 100.0,
                "ve_ne_monto_pagado": 100.0,
                "ve_ne_fecha_resolucion": "2026-12-18 14:00:00",
                "ve_ne_metodo_pago": "Pago Móvil",
                "ve_ne_banco_pago": "Banesco",
                "ve_ne_comprobante_url": "/files/fallback_pm.jpg",
                "ve_ne_historial_pagos": json.dumps([
                    {
                        "amount": 60.0,
                        "amount_bs": 65000.0,
                        "exchange_rate": 1083.33,
                        "method": "Pago Móvil",
                        "reference": "1111",
                        "screenshot_url": "/files/pm_1.jpg",
                        "paid_at": "2026-12-18 10:00:00",
                    },
                    {
                        "amount": 40.0,
                        "amount_bs": 43333.2,
                        "exchange_rate": 1083.33,
                        "method": "Pago Móvil",
                        "reference": "2222",
                        "screenshot_url": "",
                        "paid_at": "2026-12-18 14:00:00",
                    },
                ]),
                "currency": "USD",
            },
            {
                "name": "MAT-DN-2026-00201",
                "docstatus": 1,
                "posting_date": "2026-12-18",
                "seller_user": "ana@cima.ve",
                "seller_name": "Ana",
                "customer": "CLI-CASH",
                "customer_name": "Cliente Efectivo",
                "grand_total": 50.0,
                "ve_ne_estado": "Pagada",
                "ve_ne_monto_total": 50.0,
                "ve_ne_monto_pagado": 50.0,
                "ve_ne_fecha_resolucion": "2026-12-18 15:00:00",
                "ve_ne_metodo_pago": "Efectivo USD",
                "ve_ne_historial_pagos": json.dumps([
                    {"amount": 50.0, "method": "Efectivo USD", "paid_at": "2026-12-18 15:00:00"}
                ]),
                "currency": "USD",
            },
        ]
        res = compute_separated_sales_and_collections_metrics(
            notes=notes, from_date="2026-12-14", to_date="2026-12-20"
        )
        pm_cols = [c for c in res["collections"] if c["method"] == "Pago Móvil"]
        self.assertEqual(len(pm_cols), 2)
        refs = {c["reference"]: c for c in pm_cols}
        self.assertEqual(refs["1111"]["screenshot_url"], "/files/pm_1.jpg")
        self.assertEqual(refs["2222"]["screenshot_url"], "/files/fallback_pm.jpg")
        self.assertEqual(refs["1111"]["bank"], "Banesco")

        by_pm = {m["method"]: m for m in res["by_payment_method"]}
        self.assertEqual(by_pm["Pago Móvil"]["payment_count"], 2)
        self.assertEqual(by_pm["Pago Móvil"]["with_capture_count"], 2)
        self.assertEqual(by_pm["Efectivo USD"]["with_capture_count"], 0)


if __name__ == "__main__":
    unittest.main()
