"""A paid message bundled after the "placed" card must still lead to auto-delivery."""

import asyncio
import base64
import json
import unittest
from unittest.mock import AsyncMock, patch

from XianyuAutoAsync import XianyuLive


def trade_card(text, sender="buyer-1", order_id="order-1"):
    return {
        "1": {
            "2": "chat-1@goofish",
            "5": 1795244767211,
            "10": {
                "senderUserId": sender,
                "senderNick": "买家",
                "reminderContent": text,
                "reminderUrl": f"fleamarket://order_detail?id={order_id}&itemId=item-1",
            },
        }
    }


def chat_message(text, message_id, timestamp, chat_id="chat-1"):
    return {
        "1": {
            "2": f"{chat_id}@goofish",
            "5": timestamp,
            "10": {
                "senderUserId": "buyer",
                "reminderContent": text,
                "reminderUrl": "fleamarket://message_chat?itemId=item-1",
                "bizTag": json.dumps({"messageId": message_id}),
            },
        }
    }


def envelope(*messages):
    data = [
        {"data": base64.b64encode(json.dumps(message).encode()).decode()}
        for message in messages
    ]
    return {"headers": {"mid": "transport-id"}, "body": {"syncPushPackage": {"data": data}}}


class SyncPackageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.live = XianyuLive.__new__(XianyuLive)
        self.live.cookie_id = "test-seller"
        self.live.myid = "seller"
        self.live.order_status_handler = None
        self.live.processed_message_ids = {}
        self.live.processed_message_ids_lock = asyncio.Lock()
        self.live.message_expire_time = 3600
        self.live.processed_message_ids_max_size = 100
        self.live.message_debounce_lock = asyncio.Lock()
        self.live.message_debounce_tasks = {}
        self.live.message_debounce_delay = 0
        self.tasks = []
        self.live._create_tracked_task = self.track_task
        self.live.send_notification = AsyncMock()
        self.live._process_chat_message_reply = AsyncMock()
        self.websocket = AsyncMock()

    def track_task(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.append(task)
        return task

    async def test_every_message_in_one_package_is_handled(self):
        package = envelope(
            chat_message("第一条", "message-1", 1791861543000),
            chat_message("第二条", "message-2", 1791861544000, chat_id="chat-2"),
        )
        with patch("app.cookie_manager.manager", None), patch(
            "app.db_manager.db_manager.matches_message_filter", return_value=None
        ):
            await self.live.handle_message(package, self.websocket)
            if self.tasks:
                await asyncio.gather(*self.tasks)
        self.assertEqual(self.live._process_chat_message_reply.await_count, 2)

    async def test_undecodable_message_does_not_drop_the_next(self):
        package = envelope(chat_message("第二条", "message-2", 1791861544000))
        package["body"]["syncPushPackage"]["data"].insert(0, {"data": "not-a-valid-payload"})
        with patch("app.cookie_manager.manager", None), patch(
            "app.db_manager.db_manager.matches_message_filter", return_value=None
        ):
            await self.live.handle_message(package, self.websocket)
            if self.tasks:
                await asyncio.gather(*self.tasks)
        self.live._process_chat_message_reply.assert_awaited_once()


class PaidDetailFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.live = XianyuLive.__new__(XianyuLive)
        self.live.cookie_id = "test-seller"
        self.live.myid = "seller"
        self.live.delivery_sent_orders = set()
        self.live.delivery_blocked_orders = set()
        self.live.last_delivery_time = {}
        self.live.delivery_cooldown = 600
        self.live.is_lock_held = lambda key: False
        self.live._handle_auto_delivery = AsyncMock()
        self.websocket = AsyncMock()

    async def run_fallback(self, message, status="pending_ship", stored=None):
        with patch("app.db_manager.db_manager.get_order_by_id", return_value=stored):
            await self.live._deliver_if_detail_shows_paid(
                self.websocket, message, "order-1", {"order_status": status},
                "item-1", "2026-11-21 15:06:07",
            )

    async def test_placed_card_with_paid_detail_triggers_delivery(self):
        await self.run_fallback(trade_card("[我已拍下，待付款]"))
        self.live._handle_auto_delivery.assert_awaited_once()
        args = self.live._handle_auto_delivery.await_args.args
        self.assertEqual(args[3:6], ("buyer-1", "item-1", "chat-1"))

    async def test_unpaid_detail_does_not_trigger(self):
        await self.run_fallback(trade_card("[我已拍下，待付款]"), status="processing")
        self.live._handle_auto_delivery.assert_not_awaited()

    async def test_paid_message_keeps_its_own_trigger_path(self):
        await self.run_fallback(trade_card("[我已付款，等待你发货]"))
        self.live._handle_auto_delivery.assert_not_awaited()

    async def test_already_shipped_by_system_is_skipped(self):
        await self.run_fallback(trade_card("[我已拍下，待付款]"), stored={"system_shipped": True})
        self.live._handle_auto_delivery.assert_not_awaited()

    async def test_already_delivered_in_this_run_is_skipped(self):
        self.live.delivery_sent_orders.add("order-1")
        await self.run_fallback(trade_card("[我已拍下，待付款]"))
        self.live._handle_auto_delivery.assert_not_awaited()

    async def test_seller_own_card_is_skipped(self):
        await self.run_fallback(trade_card("[我已拍下，待付款]", sender="seller"))
        self.live._handle_auto_delivery.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
