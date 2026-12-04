import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

from admin_orders import OrderUpdate, update_order
from database import Base
from loyalty import (
    account_payload,
    award_order_points,
    earned_points,
    maximum_redemption,
    points_balance,
    refund_order_points,
    tier_for_spend,
)
from models import (
    LoyaltyTransaction,
    MenuItem,
    Order,
    Reservation,
    ReservationWaitlist,
    Restaurant,
    Table,
    User,
)
from orders import OrderCreate, OrderItem, create_order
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


class LoyaltyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.user = User(name="loyalty-user")
        self.menu_item = MenuItem(
            cat="main",
            name="Test dish",
            price=1000,
            discount_percent=0,
            is_active=True,
        )
        self.session.add_all([self.user, self.menu_item])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_tier_boundaries_and_reward_round_down(self):
        self.assertEqual(tier_for_spend(9999)["key"], "start")
        self.assertEqual(tier_for_spend(10_000)["key"], "silver")
        self.assertEqual(tier_for_spend(30_000)["key"], "gold")
        self.assertEqual(earned_points(199, 10_000), 13)

    def test_redemption_limit_is_seventy_five_percent(self):
        self.assertEqual(maximum_redemption(1001), 750)

    def test_checkout_uses_server_menu_price_and_redeems_points(self):
        prior_order = Order(
            user_id=self.user.id,
            items_json="[]",
            total=1000,
            subtotal=1000,
            status="delivered",
        )
        self.session.add(prior_order)
        self.session.flush()
        self.session.add(LoyaltyTransaction(
            user_id=self.user.id,
            order_id=prior_order.id,
            points=800,
            kind="earned",
        ))
        self.session.commit()

        request = Request({
            "type": "http",
            "method": "POST",
            "path": "/api/orders",
            "headers": [],
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 1234),
            "scheme": "http",
            "state": {"user": self.user},
        })
        created = create_order(
            OrderCreate(
                items=[OrderItem(id=self.menu_item.id, qty=1, price=1)],
                total=1,
                points_to_redeem=750,
            ),
            request,
            user_id=self.user.id,
            db=self.session,
        )

        self.assertEqual(created["subtotal"], 1000)
        self.assertEqual(created["total"], 250)
        self.assertEqual(created["points_redeemed"], 750)
        self.assertEqual(created["items"][0]["price"], 1000)
        self.assertEqual(points_balance(self.session, self.user.id), 50)

    def test_checkout_rejects_redemption_above_the_cap(self):
        prior_order = Order(
            user_id=self.user.id,
            items_json="[]",
            total=1000,
            subtotal=1000,
            status="delivered",
        )
        self.session.add(prior_order)
        self.session.flush()
        self.session.add(LoyaltyTransaction(
            user_id=self.user.id,
            order_id=prior_order.id,
            points=1000,
            kind="earned",
        ))
        self.session.commit()
        request = Request({
            "type": "http",
            "method": "POST",
            "path": "/api/orders",
            "headers": [],
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 1234),
            "scheme": "http",
            "state": {"user": self.user},
        })
        with self.assertRaises(HTTPException) as raised:
            create_order(
                OrderCreate(
                    items=[OrderItem(id=self.menu_item.id, qty=1)],
                    points_to_redeem=751,
                ),
                request,
                user_id=self.user.id,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 400)

    def test_award_is_idempotent_and_cancel_refund_is_recorded_once(self):
        order = Order(
            user_id=self.user.id,
            items_json="[]",
            total=1000,
            subtotal=1000,
            status="delivered",
        )
        self.session.add(order)
        self.session.flush()

        self.assertEqual(award_order_points(self.session, order, 0), 50)
        self.session.commit()
        self.assertEqual(award_order_points(self.session, order, 0), 50)

        cancelled_order = Order(
            user_id=self.user.id,
            items_json="[]",
            total=900,
            subtotal=1000,
            points_redeemed=100,
            status="cancelled",
        )
        self.session.add(cancelled_order)
        self.session.flush()
        self.assertEqual(award_order_points(self.session, cancelled_order, 0), 0)
        self.assertEqual(refund_order_points(self.session, cancelled_order), 100)
        self.session.commit()
        self.assertEqual(refund_order_points(self.session, cancelled_order), 100)
        self.assertEqual(points_balance(self.session, self.user.id), 150)
        self.assertEqual(account_payload(self.session, self.user.id)["points_balance"], 150)

    def test_admin_fulfillment_awards_once_and_terminal_status_cannot_change(self):
        order = Order(
            user_id=self.user.id,
            items_json="[]",
            total=1000,
            subtotal=1000,
            status="pending",
        )
        self.session.add(order)
        self.session.commit()

        update_order(order.id, OrderUpdate(status="ready"), self.user.id, self.user, self.session)
        self.assertEqual(points_balance(self.session, self.user.id), 0)
        update_order(order.id, OrderUpdate(status="delivered"), self.user.id, self.user, self.session)
        self.assertEqual(points_balance(self.session, self.user.id), 50)
        update_order(order.id, OrderUpdate(status="delivered"), self.user.id, self.user, self.session)
        self.assertEqual(points_balance(self.session, self.user.id), 50)

        with self.assertRaises(HTTPException) as raised:
            update_order(order.id, OrderUpdate(status="cancelled"), self.user.id, self.user, self.session)
        self.assertEqual(raised.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
