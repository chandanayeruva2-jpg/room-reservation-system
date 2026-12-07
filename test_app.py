"""Test cases TC01-TC11 from the project document.  Run:  python -m unittest -v"""
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app import create_app
from db import get_db

DAY = (date.today() + timedelta(days=7)).isoformat()


class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "DB_ENGINE": "sqlite", "DEMO_DATA": True,
                               "SQLITE_PATH": str(Path(self.tmp.name) / "test.db")})

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, client, url, **data):
        html = client.get("/login").get_data(as_text=True)
        match = re.search(r'name="csrf" value="(\w+)"', html)
        data["csrf"] = match.group(1)
        return client.post(url, data=data, follow_redirects=True)

    def login(self, who="faculty", password="User@123"):
        client = self.app.test_client()
        response = self.post(client, "/login", email=f"{who}@example.com", password=password)
        return client, response.get_data(as_text=True)

    def book(self, client, start="10:00", end="12:00"):
        return self.post(client, "/reserve", room_id=1, date=DAY, start=start, end=end,
                         purpose="Guest Lecture").get_data(as_text=True)

    def status(self, reservation_id=1):
        with self.app.app_context():
            return get_db().one("SELECT status FROM reservation WHERE reservation_id=?",
                                (reservation_id,))["status"]

    def decide(self, decision="Approved", reservation_id=1):
        hod, _ = self.login("hod", "Hod@123")
        return self.post(hod, f"/approvals/{reservation_id}",
                         decision=decision).get_data(as_text=True)

    def free_rooms(self, client):
        return client.get(f"/search?date={DAY}&start=10:00&end=12:00").get_data(as_text=True)

    def test_tc01_valid_login(self):
        self.assertIn("My bookings", self.login()[1])

    def test_tc02_invalid_password(self):
        self.assertIn("Invalid email or password", self.login(password="wrong")[1])

    def test_tc03_admin_adds_room(self):
        admin, _ = self.login("admin", "Admin@123")
        page = self.post(admin, "/admin/rooms", room_name="Lab 2", building="Tech", floor=1,
                         capacity=30, room_type="Lab", facilities="AC", status="Active")
        self.assertIn("Room added", page.get_data(as_text=True))

    def test_tc04_search(self):
        self.assertIn("Seminar Hall 1", self.free_rooms(self.login()[0]))

    def test_tc05_free_slot_is_pending(self):
        self.assertIn("Request saved as Pending", self.book(self.login()[0]))
        self.assertEqual(self.status(), "Pending")

    def test_tc06_conflict_blocked(self):
        client, _ = self.login()
        self.book(client)
        self.decide()
        self.assertIn("Conflict", self.book(client, "11:00", "13:00"))
        self.assertIn("Request saved", self.book(client, "12:00", "13:00"))

    def test_tc06_second_overlapping_approval_blocked(self):
        client, _ = self.login()
        self.book(client)
        self.book(client)
        self.decide()
        self.assertIn("Conflict", self.decide(reservation_id=2))
        self.assertEqual(self.status(2), "Pending")

    def test_tc07_approve_notifies(self):
        client, _ = self.login()
        self.book(client)
        self.decide()
        self.assertEqual(self.status(), "Approved")
        self.assertIn("was approved", client.get("/notifications").get_data(as_text=True))

    def test_tc08_reject_releases_slot(self):
        client, _ = self.login()
        self.book(client)
        self.decide("Rejected")
        self.assertEqual(self.status(), "Rejected")
        self.assertIn("Seminar Hall 1", self.free_rooms(client))

    def test_tc09_cancel(self):
        client, _ = self.login()
        self.book(client)
        self.decide()
        self.assertNotIn("Seminar Hall 1", self.free_rooms(client))
        self.post(client, "/reservation/1/cancel")
        self.assertEqual(self.status(), "Cancelled")
        self.assertIn("Seminar Hall 1", self.free_rooms(client))

    def test_tc10_report(self):
        client, _ = self.login()
        self.book(client)
        self.decide()
        hod, _ = self.login("hod", "Hod@123")
        period = f"from={DAY}&to={DAY}"
        self.assertIn("2.0", hod.get(f"/reports?{period}").get_data(as_text=True))
        self.assertIn("Guest Lecture",
                      hod.get(f"/reports/bookings.csv?{period}").get_data(as_text=True))

    def test_tc11_access_denied(self):
        self.assertEqual(self.login()[0].get("/admin/users").status_code, 403)

    def test_modify_returns_to_pending(self):
        client, _ = self.login()
        self.book(client)
        self.decide()
        self.post(client, "/reservation/1/edit", room_id=1, date=DAY, start="14:00",
                  end="15:00", purpose="Moved")
        self.assertEqual(self.status(), "Pending")

    def test_every_page_loads(self):
        for who, password, urls in (
                ("faculty", "User@123", ["/", "/search", "/availability", "/notifications"]),
                ("hod", "Hod@123", ["/approvals", "/reports"]),
                ("admin", "Admin@123", ["/admin/rooms", "/admin/users",
                                        "/admin/departments", "/admin/rules"])):
            client, _ = self.login(who, password)
            for url in urls:
                self.assertEqual(client.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
