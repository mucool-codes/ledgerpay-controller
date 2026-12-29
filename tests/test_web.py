import pytest
from fastapi.testclient import TestClient

from controller.audit import Book
from controller.run import run_day
from controller.web import create_app


@pytest.fixture()
def client():
    book = Book(":memory:")
    run_day("dev", None, book)
    return TestClient(create_app(book, "dev"))


def test_approve_through_the_screen(client):
    day = client.get("/api/day").json()
    assert day["matched"] + len(day["findings"]) >= day["payments"]
    small = next(f for f in day["findings"] if f["status"] == "waiting" and not f["second_approval"])
    url = f"/api/cases/{small['case_id']}/decision"
    assert client.post(url, json={"person": " ", "approve": True}).status_code == 409
    assert client.post(url, json={"person": "Asha", "approve": True}).json() == {"status": "approved"}
    trail = client.get(f"/api/cases/{small['case_id']}").json()["trail"]
    assert [t["event"] for t in trail][-2:] == ["finding", "approved"]


def test_another_website_cannot_press_approve(client):
    r = client.post(
        "/api/cases/x/decision",
        json={"person": "a", "approve": True},
        headers={"origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert client.get("/api/day", headers={"host": "evil.example"}).status_code == 403
