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
    TowerBlockDrop,
    account_payload,
    award_order_points,
    drop_tower_block,
    earned_points,
    maximum_redemption,
    points_balance,
    refund_order_points,
    start_tower_game,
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
    TowerGameProgress,
    TowerGameSession,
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

    def test_tower_game_rewards_every_twenty_valid_blocks_and_points_redeem_at_checkout(self):
        game = start_tower_game(current_user=self.user, db=self.session)
        total_awarded = 0

        for drop_index in range(40):
            session = self.session.query(TowerGameSession).filter(
                TowerGameSession.id == game["session_id"]
            ).first()
            speed = (5 + min(session.height * 0.1, 3)) * 60
            session.last_drop_at = datetime.now(timezone.utc) - timedelta(seconds=320 / speed)
            self.session.commit()

            result = drop_tower_block(
                TowerBlockDrop(
                    session_id=game["session_id"],
                    drop_index=drop_index,
                    left=320,
                ),
                current_user=self.user,
                db=self.session,
            )
            self.assertTrue(result["accepted"])
            total_awarded += result["points_awarded"]

        self.assertEqual(total_awarded, 2)
        self.assertEqual(points_balance(self.session, self.user.id), 2)
        account = account_payload(self.session, self.user.id)
        self.assertEqual(account["points_balance"], 2)
        self.assertEqual(
            [item["kind"] for item in account["transactions"]].count("game_earned"),
            2,
        )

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
                items=[OrderItem(id=self.menu_item.id, qty=1)],
                points_to_redeem=2,
            ),
            request,
            user_id=self.user.id,
            db=self.session,
        )
        self.assertEqual(created["points_redeemed"], 2)
        self.assertEqual(points_balance(self.session, self.user.id), 0)

    def test_tower_game_drop_retry_does_not_award_blocks_twice(self):
        game = start_tower_game(current_user=self.user, db=self.session)
        session = self.session.query(TowerGameSession).filter(
            TowerGameSession.id == game["session_id"]
        ).first()
        session.last_drop_at = datetime.now(timezone.utc) - timedelta(seconds=320 / 300)
        self.session.commit()
        payload = TowerBlockDrop(session_id=game["session_id"], drop_index=0, left=320)

        first = drop_tower_block(payload, current_user=self.user, db=self.session)
        retry = drop_tower_block(payload, current_user=self.user, db=self.session)

        progress = self.session.query(TowerGameProgress).filter(
            TowerGameProgress.user_id == self.user.id
        ).first()
        self.assertTrue(first["accepted"])
        self.assertTrue(retry["accepted"])
        self.assertEqual(progress.total_blocks, 1)

    def test_tower_game_session_cannot_be_used_by_another_user(self):
        game = start_tower_game(current_user=self.user, db=self.session)
        other_user = User(name="other-player")
        self.session.add(other_user)
        self.session.commit()

        with self.assertRaises(HTTPException) as raised:
            drop_tower_block(
                TowerBlockDrop(session_id=game["session_id"], drop_index=0, left=320),
                current_user=other_user,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
