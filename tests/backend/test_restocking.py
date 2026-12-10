"""
Tests for restocking endpoints and the restocking fields on demand forecasts.
"""
from datetime import datetime


def make_payload(budget=10000, items=None):
    if items is None:
        items = [
            {"item_sku": "WDG-001", "item_name": "Industrial Widget Type A",
             "quantity": 100, "unit_cost": 42.5, "lead_time_days": 7},
            {"item_sku": "MTR-304", "item_name": "Electric Motor 5HP",
             "quantity": 5, "unit_cost": 385.0, "lead_time_days": 21},
        ]
    return {"budget": budget, "items": items}


class TestRestockingEndpoints:
    def test_get_orders_empty(self, client):
        """No orders submitted yet"""
        response = client.get("/api/restocking/orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_order_success(self, client):
        """Valid order returns 201 with computed totals and lead time"""
        response = client.post("/api/restocking/orders", json=make_payload())
        assert response.status_code == 201
        data = response.json()
        assert data["order_number"].startswith("RST-")
        assert data["status"] == "Submitted"
        assert abs(data["total_cost"] - (100 * 42.5 + 5 * 385.0)) < 0.01
        # Lead time is the slowest item
        assert data["lead_time_days"] == 21

    def test_expected_delivery_matches_lead_time(self, client):
        """expected_delivery is order_date plus lead_time_days"""
        data = client.post("/api/restocking/orders", json=make_payload()).json()
        order_date = datetime.fromisoformat(data["order_date"])
        delivery = datetime.fromisoformat(data["expected_delivery"])
        assert (delivery - order_date).days == data["lead_time_days"]

    def test_created_order_is_listed_newest_first(self, client):
        """Submitted orders appear in the list, newest first"""
        first = client.post("/api/restocking/orders", json=make_payload()).json()
        second = client.post("/api/restocking/orders", json=make_payload()).json()
        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == [second["id"], first["id"]]

    def test_over_budget_rejected(self, client):
        """Total above budget is rejected and not stored"""
        response = client.post("/api/restocking/orders", json=make_payload(budget=100))
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restocking/orders").json() == []

    def test_empty_items_rejected(self, client):
        """An order needs at least one item"""
        response = client.post("/api/restocking/orders", json=make_payload(items=[]))
        assert response.status_code == 400

    def test_non_positive_quantity_rejected(self, client):
        """Zero or negative quantities fail validation"""
        for qty in (0, -3):
            items = [{"item_sku": "X", "item_name": "X", "quantity": qty,
                      "unit_cost": 1.0, "lead_time_days": 1}]
            response = client.post("/api/restocking/orders", json=make_payload(items=items))
            assert response.status_code == 422

    def test_missing_fields_rejected(self, client):
        """Malformed body fails validation"""
        response = client.post("/api/restocking/orders", json={"budget": 100})
        assert response.status_code == 422


class TestDemandRestockingFields:
    def test_demand_includes_cost_supplier_lead_time(self, client):
        """Forecasts carry the data the Restocking tab needs"""
        data = client.get("/api/demand").json()
        assert len(data) > 0
        for forecast in data:
            assert forecast["unit_cost"] > 0
            assert forecast["supplier_name"]
            assert forecast["lead_time_days"] > 0
