"""
Tests for the restocking order API endpoints.
"""
import pytest

from main import orders as _orders


class TestRestockingEndpoints:
    """Test suite for restocking-related endpoints."""

    @pytest.fixture(autouse=True)
    def restore_orders(self):
        """mock_data.orders is module-level and survives across tests in a session."""
        baseline = len(_orders)
        yield
        del _orders[baseline:]

    def test_create_restock_order_returns_201(self, client):
        """Test that a valid restock order is created successfully."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "WDG-001", "quantity": 150}],
            "budget": 2250
        })
        assert response.status_code == 201

        data = response.json()
        assert data["order_number"].startswith("RST-")
        assert data["order_type"] == "restocking"
        assert data["customer"] == "Internal Restocking"

    def test_server_reprices_from_forecast_data(self, client):
        """Test that the server ignores any client-supplied pricing and recomputes from forecasts."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "WDG-001", "quantity": 10}]
        })
        assert response.status_code == 201

        data = response.json()
        assert data["items"][0]["unit_price"] == 12.50
        assert data["total_value"] == 125.00

    def test_lead_time_is_max_across_items(self, client):
        """Test that lead_time_days is the max lead time across all line items."""
        response = client.post("/api/restocking/orders", json={
            "items": [
                {"item_sku": "WDG-001", "quantity": 1},   # lead_time_days: 10
                {"item_sku": "BRG-102", "quantity": 1}     # lead_time_days: 14
            ]
        })
        assert response.status_code == 201
        assert response.json()["lead_time_days"] == 14

    def test_expected_delivery_matches_order_date_plus_lead_time(self, client):
        """Test that expected_delivery equals order_date + lead_time_days."""
        from datetime import datetime

        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "GSK-203", "quantity": 1}]  # lead_time_days: 7
        })
        assert response.status_code == 201

        data = response.json()
        order_date = datetime.fromisoformat(data["order_date"])
        expected_delivery = datetime.fromisoformat(data["expected_delivery"])
        assert (expected_delivery - order_date).days == 7

    def test_order_type_and_lead_time_survive_response_model(self, client):
        """Direct tripwire for the silent-drop failure: response_model must not strip new fields."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "WDG-001", "quantity": 1}]
        })
        data = response.json()
        assert "order_type" in data
        assert "lead_time_days" in data
        assert data["order_type"] == "restocking"
        assert isinstance(data["lead_time_days"], int)

    def test_post_then_get_round_trip(self, client):
        """Test that a submitted order appears in GET /api/restocking/orders."""
        post_response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "FLT-405", "quantity": 5}]
        })
        created_id = post_response.json()["id"]

        get_response = client.get("/api/restocking/orders")
        assert get_response.status_code == 200
        ids = [o["id"] for o in get_response.json()]
        assert created_id in ids

    def test_restock_order_appears_in_all_orders(self, client):
        """Restock orders must stay visible in GET /api/orders (dashboard cross-checks against it)."""
        post_response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "VLV-506", "quantity": 1}]
        })
        created_id = post_response.json()["id"]

        all_orders_response = client.get("/api/orders")
        ids = [o["id"] for o in all_orders_response.json()]
        assert created_id in ids

    def test_dashboard_stays_consistent_after_submission(self, client):
        """Test that pending_orders on the dashboard still matches /api/orders after a submission."""
        client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "CTL-330", "quantity": 1}]
        })

        all_orders = client.get("/api/orders").json()
        pending_count = sum(
            1 for order in all_orders
            if order["status"].lower() in ["processing", "backordered"]
        )

        dashboard = client.get("/api/dashboard/summary").json()
        assert dashboard["pending_orders"] == pending_count

    def test_filters_do_not_500_after_submission(self, client):
        """Guard against the None-category landmine: filters must not 500 once a restock order exists."""
        client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "PSU-501", "quantity": 1}]
        })

        assert client.get("/api/orders?category=Sensors").status_code == 200
        assert client.get("/api/orders?warehouse=Tokyo").status_code == 200
        assert client.get("/api/orders?status=Processing").status_code == 200
        assert client.get("/api/orders?month=2025-01").status_code == 200
        assert client.get("/api/dashboard/summary?category=Sensors").status_code == 200

    def test_ids_and_order_numbers_unique_across_multiple_posts(self, client):
        """Test that concurrent-style sequential posts get unique ids beyond the seeded 250."""
        ids = []
        numbers = []
        for _ in range(3):
            response = client.post("/api/restocking/orders", json={
                "items": [{"item_sku": "WDG-001", "quantity": 1}]
            })
            data = response.json()
            ids.append(data["id"])
            numbers.append(data["order_number"])

        assert len(set(ids)) == 3
        assert len(set(numbers)) == 3
        assert all(int(i) > 250 for i in ids)

    def test_unknown_sku_returns_400(self, client):
        """Test that an unknown SKU returns 400."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "NOT-A-SKU", "quantity": 1}]
        })
        assert response.status_code == 400

    def test_over_budget_returns_400(self, client):
        """Test that a total exceeding the supplied budget returns 400."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"item_sku": "MTR-304", "quantity": 10}],
            "budget": 1
        })
        assert response.status_code == 400

    def test_empty_items_returns_422(self, client):
        """Test that an empty items list fails validation."""
        response = client.post("/api/restocking/orders", json={"items": []})
        assert response.status_code == 422

    def test_duplicate_skus_are_merged(self, client):
        """Test that duplicate SKUs in the request are merged rather than erroring."""
        response = client.post("/api/restocking/orders", json={
            "items": [
                {"item_sku": "WDG-001", "quantity": 5},
                {"item_sku": "WDG-001", "quantity": 3}
            ]
        })
        assert response.status_code == 201

        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["quantity"] == 8
