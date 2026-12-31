"""Private invite semantics using Telethon's actual resolver and RPC types."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from test_local import backend_module as backend
from telethon import errors, functions, types


class ForwardInvites(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.b = backend.Backend(Path(home.name))
        self.addAsyncCleanup(self.b.close)
        self.key = "invite:GoodInviteHash"
        items = self.b.forward_links("https://t.me/+GoodInviteHash\n@nhomb")
        self.cid = self.b.forward_add([1], "https://t.me/kenh/12", items)
        self.state = dict(slot=1, cluster=self.cid, running=True, sent=0, failed=0, retry_wait=0)
        self.date = datetime.now(timezone.utc)
        self.source = self.channel(42)
        self.group = self.channel(53)
        self.checks = [types.ChatInvite("QA", types.PhotoEmpty(1), 10, 0)]
        self.imports = [types.Updates([], [], [self.group], self.date, 0)]
        self.calls = []
        self.forwards = []
        self.c = self.b.factory(None, 12345, "a" * 32, receive_updates=False, flood_sleep_threshold=0)
        self.c._sender._user_connected = True
        self.c._sender.send = self.respond
        self.addAsyncCleanup(backend._close_client, self.c)

    def channel(self, number, **kwargs):
        return types.Channel(number, "QA", types.ChatPhotoEmpty(), self.date,
                             access_hash=1000 + number, megagroup=True, **kwargs)

    def respond(self, request, ordered=False):
        # Leave resolution, InvokeWithoutUpdates and forward_messages to Telethon.
        request = request.query
        self.calls.append((type(request).__name__, getattr(request, "hash", None)))
        if isinstance(request, functions.messages.CheckChatInviteRequest):
            reply = self.checks[0]
            if len(self.checks) > 1:
                self.checks.pop(0)
        elif isinstance(request, functions.messages.ImportChatInviteRequest):
            reply = self.imports.pop(0)
        elif isinstance(request, functions.messages.ForwardMessagesRequest):
            dest = request.to_peer.channel_id
            self.forwards.append((dest, request.from_peer.channel_id, request.id, bool(request.drop_author)))
            message = types.Message(99, types.PeerChannel(dest), message="QA", date=self.date, out=True)
            reply = types.Updates([types.UpdateMessageID(99, request.random_id[0]),
                                   types.UpdateNewChannelMessage(message, 1, 1)], [], [], self.date, 0)
        else:
            raise AssertionError(type(request).__name__)
        result = asyncio.get_running_loop().create_future()
        if isinstance(reply, Exception):
            result.set_exception(reply)
        else:
            result.set_result(reply)
        return result

    async def attempt(self, expected):
        outcome = await self.b._forward_one(self.c, self.state, 1, self.key, (self.source, 12))
        row = next(r for r in self.b.forward_rows(1) if r["key"] == self.key)
        self.assertEqual((outcome, row["state"]), (expected, expected), row["note"])
        self.assertTrue(self.state["running"])
        self.assertEqual(self.b.forward_cluster(self.cid)["pending"], 1)
        self.assertEqual(self.forwards, [(53, 42, [12], False)] if expected == "sent" else [])
        return row["note"]

    async def test_valid_private_link_imports_its_hash_and_forwards_to_the_joined_chat(self):
        await self.attempt("sent")
        self.assertEqual(self.calls, [("CheckChatInviteRequest", "GoodInviteHash"),
                                      ("ImportChatInviteRequest", "GoodInviteHash"),
                                      ("ForwardMessagesRequest", None)])

    async def test_existing_member_does_not_join_again(self):
        self.checks = [types.ChatInviteAlready(self.group)]
        await self.attempt("sent")
        self.assertEqual(len(self.calls), 2)

    async def test_preview_is_not_membership(self):
        self.checks = [types.ChatInvitePeek(self.channel(53, left=True), self.date)]
        self.imports = [errors.InviteRequestSentError(None)]
        self.assertIn("chưa được duyệt", await self.attempt("skipped"))

    async def test_approval_required_skips_without_requesting_or_forwarding(self):
        self.checks[0].request_needed = True
        self.assertIn("duyệt", await self.attempt("skipped"))
        self.assertEqual(self.calls, [("CheckChatInviteRequest", "GoodInviteHash")])

    async def test_peek_requiring_approval_cannot_be_used_as_a_destination(self):
        self.checks = [types.ChatInvitePeek(self.channel(53, join_request=True), self.date)]
        self.assertIn("duyệt", await self.attempt("skipped"))
        self.assertEqual(len(self.calls), 1)

    async def test_paid_invite_cannot_trigger_a_subscription(self):
        self.checks[0].subscription_pricing = types.StarsSubscriptionPricing(3600, 1)
        self.assertIn("phí", await self.attempt("skipped"))
        self.assertEqual(len(self.calls), 1)

    async def test_membership_race_rechecks_the_same_invite(self):
        self.imports = [errors.UserAlreadyParticipantError(None)]
        self.checks.append(types.ChatInviteAlready(self.group))
        await self.attempt("sent")
        self.assertEqual(self.calls[2], ("CheckChatInviteRequest", "GoodInviteHash"))

    async def test_ambiguous_import_does_not_forward_to_the_first_unrelated_chat(self):
        self.imports = [types.Updates([], [], [self.channel(99), self.group], self.date, 0)]
        self.checks.append(types.ChatInviteAlready(self.group))
        await self.attempt("sent")
        self.assertEqual(self.calls[2], ("CheckChatInviteRequest", "GoodInviteHash"))

    async def test_incomplete_import_without_confirmed_membership_skips_this_group(self):
        self.imports = [types.UpdatesTooLong()]
        self.assertIn("nhóm", await self.attempt("skipped"))
        self.assertEqual(len(self.calls), 3)

    async def test_invite_expired_after_preview_has_a_vietnamese_reason(self):
        self.imports = [errors.InviteHashExpiredError(None)]
        self.assertIn("hết hạn", await self.attempt("skipped"))

    async def test_group_limit_is_not_treated_as_an_existing_membership(self):
        self.imports = [errors.ChannelsTooMuchError(None)]
        self.assertIn("giới hạn nhóm", await self.attempt("skipped"))

    async def test_flood_during_import_preserves_the_round_and_retries_the_invite(self):
        self.imports.insert(0, errors.FloodWaitError(None, capture=1305))
        holds = []

        async def wait(state, seconds):
            holds.append((state["hold"], seconds, self.b.forward_cluster(self.cid)["pending"]))

        self.b._forward_wait = wait
        await self.attempt("sent")
        self.assertEqual(holds, [("flood", 1305, 2)])
