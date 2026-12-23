"""
Unit test for userbot.handle_new_message - specifically verifies that a
"close" style message triggers processing as a BREAKEVEN signal (because
ENABLE_BREAKEVEN_SIGNALS maps both CLOSE and BREAKEVEN to BREAKEVEN) and
that the message is forwarded to the archive when processing succeeds.

This test creates a minimal fake event / message object with only the
attributes accessed by `handle_new_message`.
"""

import unittest
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

# Import the function and types to test
import sys
import os

# Add the project root to sys.path so 'userbot' can be imported
TEST_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TEST_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Patch 'telethon' with required attributes before importing userbot
sys.modules["telethon"] = SimpleNamespace(TelegramClient=None, events=None)

from config import signal_path
import userbot as ub


class FakeMessage:
    def __init__(self, text, msg_id, is_reply=False, reply_to_msg_id=None):
        self.text = text
        self.id = msg_id
        self.is_reply = is_reply
        self.reply_to_msg_id = reply_to_msg_id
        self.date = None

    async def get_reply_message(self):
        # Return a truthy object to simulate the original message being retrievable
        return SimpleNamespace(text="original")


class FakeEvent:
    def __init__(self, message, chat_title=None, chat_id=None):
        self.message = message
        # Simulate Telethon event.chat object which may have title or username
        self.chat = (
            SimpleNamespace(title=chat_title) if chat_title is not None else None
        )
        self.chat_id = chat_id


class TestHandleNewMessage(unittest.TestCase):
    def setUp(self):
        # Ensure mapping is clean before each test
        ub.message_id_to_group_id.clear()

    def test_handle_non_reply_close_signal(self):
        """
        Simulate a non-reply message that contains a 'close' instruction.
        Expectation:
         - userbot.process_signal is called with "BREAKEVEN" and the mapped group id
           (ENABLE_BREAKEVEN_SIGNALS maps both CLOSE and BREAKEVEN to BREAKEVEN)
         - userbot.forward_to_archive is awaited with the original message, channel title and the same group id
        """
        # The message text to test (should be interpreted as a "close" style message)
        signal_text = """
        Gold Sell now 3969-3973

        Sl : 3976

        TP1: 3963
        TP2:3955
        """
        message_text = (
            "GOLD SELL HIT TP 1☄️‼️\n\n"
            "👉👉+30pips hit!\n\n"
            "MOVE SL TO ENTRY AND SECURE SOME PROFITS 🫦 "
        )

        # Setup fake message and event
        mapped_gid = 12345
        chat_title = "TestChannel"

        fake_signal_message = FakeMessage(
            text=signal_text,
            msg_id=mapped_gid,
            is_reply=False,
        )
        signal_event = FakeEvent(
            fake_signal_message, chat_title=chat_title, chat_id=111
        )

        fake_close_message = FakeMessage(
            text=message_text,
            msg_id=67890,
            is_reply=False,
        )
        close_event = FakeEvent(fake_close_message, chat_title=chat_title, chat_id=111)

        # Patch process_signal and forward_to_archive to monitor calls
        with (
            patch.object(
                ub, "process_new_standard_signal", new_callable=AsyncMock
            ) as standard_signal_mock,
            patch.object(ub, "process_signal", new_callable=Mock) as proc_mock,
            patch.object(
                ub, "forward_to_archive", new_callable=AsyncMock
            ) as archive_mock,
            patch.object(
                ub, "find_latest_group_id_for_channel", new_callable=Mock
            ) as latest_gid_mock,
            patch.object(ub, "logger") as logger_mock,
        ):
            # Setup mocks
            standard_signal_mock.return_value = (
                mapped_gid  # First message creates group ID
            )
            proc_mock.return_value = True  # Second message processing succeeds
            latest_gid_mock.return_value = mapped_gid  # Latest group ID lookup succeeds

            # Process the first message (signal)
            asyncio.run(ub.handle_new_message(signal_event))

            # Verify first message was processed as standard signal
            self.assertTrue(
                standard_signal_mock.await_count >= 1,
                "process_new_standard_signal was not awaited for first message",
            )

            # Process the second message (close)
            asyncio.run(ub.handle_new_message(close_event))

            # Validate the arguments passed to process_signal for the close message
            called_args = proc_mock.call_args[0]  # positional args of the last call
            # First argument should be BREAKEVEN (CLOSE is remapped to BREAKEVEN)
            self.assertEqual(
                called_args[0],
                "BREAKEVEN",
                "process_signal was not called with BREAKEVEN signal type",
            )
            # Second argument should be the mapped group id
            self.assertEqual(
                called_args[1],
                mapped_gid,
                "process_signal was not called with the expected group id",
            )

            # Ensure forward_to_archive was awaited twice (once for each message)
            self.assertEqual(
                archive_mock.await_count,
                2,
                "forward_to_archive should be called twice (once for each message)",
            )

            # Check the second call to forward_to_archive (for the close message)
            second_call_args = archive_mock.call_args_list[1][0]
            self.assertIs(
                second_call_args[0],
                fake_close_message,
                "forward_to_archive did not receive the correct close message",
            )
            self.assertEqual(
                second_call_args[1],
                chat_title,
                "forward_to_archive did not receive the correct chat title",
            )
            self.assertEqual(
                second_call_args[2],
                mapped_gid,
                "forward_to_archive did not receive the correct group id",
            )


class TestWarmupModifyGidMapping(unittest.TestCase):
    """
    Regression tests: the follow-up full signal that replies to a warmup
    placeholder reuses the warmup's GID, but must also register its OWN
    message id in the GID map. Otherwise a later reply (e.g. breakeven)
    targeting that full-signal message - rather than the original warmup
    placeholder - could never resolve its GID.
    """

    def setUp(self):
        ub.message_id_to_group_id.clear()
        ub.pending_warmup_gids.clear()

    def test_breakeven_reply_to_full_signal_message_resolves_gid(self):
        """
        End-to-end: warmup placeholder (msg 1001) already mapped to GID 555.
        A reply to it with the full signal (msg 1002) must register msg 1002
        -> GID 555 too, so a later breakeven reply to msg 1002 (msg 1003)
        can still resolve GID 555.
        """
        chat_title = ub.WARMUP_SIGNAL_CHANNEL
        ub.message_id_to_group_id[1001] = 555
        ub.pending_warmup_gids[ub.clean_channel_name(chat_title)] = 555

        def fake_add_gid_mapping(message_id, group_id):
            ub.message_id_to_group_id[message_id] = group_id

        full_signal_message = FakeMessage(
            text="Modify order: BUY XAUUSD at 4509 sl: 4498 tp: 4520",
            msg_id=1002,
            is_reply=True,
            reply_to_msg_id=1001,
        )
        full_signal_event = FakeEvent(full_signal_message, chat_title=chat_title)

        breakeven_message = FakeMessage(
            text="Breakeven please",
            msg_id=1003,
            is_reply=True,
            reply_to_msg_id=1002,
        )
        breakeven_event = FakeEvent(breakeven_message, chat_title=chat_title)

        with (
            patch.object(ub, "add_signal_to_queue", return_value=True),
            patch.object(ub, "add_gid_mapping", side_effect=fake_add_gid_mapping),
            patch.object(ub, "process_signal", new_callable=Mock) as proc_mock,
            patch.object(ub, "forward_to_archive", new_callable=AsyncMock),
        ):
            proc_mock.return_value = True

            # Full signal arrives as a reply to the warmup placeholder
            asyncio.run(ub.handle_new_message(full_signal_event))
            self.assertEqual(
                ub.message_id_to_group_id.get(1002),
                555,
                "Full-signal message's own id should be mapped to the warmup GID",
            )

            # Breakeven arrives as a reply to the full signal message (not the warmup placeholder)
            asyncio.run(ub.handle_new_message(breakeven_event))

            proc_mock.assert_called_once()
            called_args = proc_mock.call_args[0]
            self.assertEqual(called_args[0], "BREAKEVEN")
            self.assertEqual(called_args[1], 555)


class TestPendingWarmupPerChannel(unittest.TestCase):
    """
    Regression tests: pending warmup GIDs are tracked per source channel, so
    a second channel's warmup placeholder cannot overwrite/clobber a first
    channel's still-pending warmup GID before its own follow-up message
    arrives (see pending_warmup_gids in userbot.py).
    """

    def setUp(self):
        ub.pending_warmup_gids.clear()
        ub.message_id_to_group_id.clear()

    def test_two_channels_pending_warmups_do_not_clobber_each_other(self):
        with (
            patch.object(ub, "add_signal_to_queue", return_value=True),
            patch.object(ub, "get_next_group_id", side_effect=[101, 202]),
            patch.object(ub, "add_gid_mapping"),
        ):
            gid_a = asyncio.run(
                ub.process_warmup_signal("BUY NOW GOLD", 1, None, "Apple")
            )
            gid_b = asyncio.run(
                ub.process_warmup_signal("SELL NOW GOLD", 2, None, "Boss FX")
            )

        self.assertEqual(gid_a, 101)
        self.assertEqual(gid_b, 202)
        # Both channels' pending GIDs must still be tracked independently
        self.assertEqual(ub.pending_warmup_gids[ub.clean_channel_name("Apple")], 101)
        self.assertEqual(ub.pending_warmup_gids[ub.clean_channel_name("Boss FX")], 202)

        # Apple's follow-up (TP/SL) must resolve to its own GID (101), not Boss FX's
        signal_data = SimpleNamespace(
            symbol="XAUUSD", take_profits=[4520], stop_loss=4498, timestamp_utc=123
        )
        with patch.object(ub, "add_signal_to_queue", return_value=True):
            result_gid = asyncio.run(
                ub.process_warmup_signal_modify(
                    signal_data, None, ub.clean_channel_name("Apple")
                )
            )

        self.assertEqual(result_gid, 101)
        # Apple's pending GID is now cleared, but Boss FX's must remain untouched
        self.assertNotIn(ub.clean_channel_name("Apple"), ub.pending_warmup_gids)
        self.assertEqual(ub.pending_warmup_gids[ub.clean_channel_name("Boss FX")], 202)


class TestDetectSignalTypeRiskFree(unittest.TestCase):
    def test_going_risk_free_is_breakeven(self):
        """Messages containing 'going risk free' should be detected as BREAKEVEN."""
        result = ub.detect_signal_type("Going risk free 🔒", ub.stoploss_regexp)
        self.assertEqual(result, "BREAKEVEN")

    def test_go_risk_free_is_breakeven(self):
        """Messages containing 'go risk free' should be detected as BREAKEVEN."""
        result = ub.detect_signal_type("Go risk free now!", ub.stoploss_regexp)
        self.assertEqual(result, "BREAKEVEN")

    def test_sl_to_be_is_breakeven(self):
        """'SL to BE' (case-insensitive) should be detected as BREAKEVEN."""
        for text in ["SL to BE", "sl to be", "Sl To Be", "Move SL to BE now 🔒"]:
            result = ub.detect_signal_type(text, ub.stoploss_regexp)
            self.assertEqual(result, "BREAKEVEN", f"'{text}' should be BREAKEVEN")


if __name__ == "__main__":
    unittest.main()
