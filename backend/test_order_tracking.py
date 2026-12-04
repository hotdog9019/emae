import unittest
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from admin_orders import OrderUpdate
from database import Base
from models import Reservation, ReservationWaitlist, Restaurant, Table, User
from reservations import refresh_waitlist_offers


class OrderUpdateTests(unittest.TestCase):
    def test_delivery_status_and_estimate_are_validated(self):
        update = OrderUpdate(status="on_the_way", estimated_minutes=25)
        self.assertEqual(update.status, "on_the_way")
        self.assertEqual(update.estimated_minutes, 25)

    def test_estimate_has_a_bounded_range(self):
        with self.assertRaises(ValidationError):
            OrderUpdate(estimated_minutes=241)


class WaitlistTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()

        self.user = User(name="waitlist-user")
        self.second_user = User(name="second-user")
        self.restaurant = Restaurant(name="Test restaurant", address="Test address")
        self.session.add_all([self.user, self.second_user, self.restaurant])
        self.session.flush()
        self.table = Table(restaurant_id=self.restaurant.id, name="Table 1", seats=2, is_blocked=False)
        self.session.add(self.table)
        self.session.flush()
        self.reservation = Reservation(
            user_id=self.user.id,
            email="user@example.com",
            phone="+79990000000",
            date="2099-12-30",
            time="19:00",
            guests=2,
            restaurant_id=self.restaurant.id,
            table_id=self.table.id,
            table_ids_json=f"[{self.table.id}]",
            is_cancelled=False,
        )
        self.first_entry = ReservationWaitlist(
            user_id=self.user.id,
            restaurant_id=self.restaurant.id,
            date="2099-12-30",
            time="19:00",
            guests=2,
            phone="+79990000000",
            status="waiting",
        )
        self.second_entry = ReservationWaitlist(
            user_id=self.second_user.id,
            restaurant_id=self.restaurant.id,
            date="2099-12-30",
            time="19:00",
            guests=2,
            phone="+79990000001",
            status="waiting",
        )
        self.session.add_all([self.reservation, self.first_entry, self.second_entry])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_freed_table_is_offered_once_and_offer_expires_to_next_guest(self):
        refresh_waitlist_offers(self.session)
        self.assertEqual(self.first_entry.status, "waiting")
        self.assertEqual(self.second_entry.status, "waiting")

        self.reservation.is_cancelled = True
        self.session.commit()
        refresh_waitlist_offers(self.session)
        self.assertEqual(self.first_entry.status, "available")
        self.assertEqual(self.first_entry.offered_table_id, self.table.id)
        self.assertEqual(self.second_entry.status, "waiting")

        self.first_entry.notified_at = datetime.now(timezone.utc) - timedelta(minutes=16)
        self.session.commit()
        refresh_waitlist_offers(self.session)
        self.assertEqual(self.first_entry.status, "expired")
        self.assertEqual(self.second_entry.status, "available")


if __name__ == "__main__":
    unittest.main()
