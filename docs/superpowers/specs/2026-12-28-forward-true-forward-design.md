# Forward as a real forward — design

**Date:** 2026-12-28
**Status:** approved by the user in conversation

## Intent

Groups currently receive `send_message(body, formatting_entities=[TextUrl])`: one
invisible word joiner carrying the post as a hidden link. Telegram turns that
into a link preview card. That is not what a person gets when they press
"Forward": there is no "Được chuyển tiếp từ <kênh>" line, the card depends on the
group's preview setting (groups with previews off see nothing at all), and every
send makes Telegram fetch the post page to build a preview.

The user wants the groups to see exactly what a real forward looks like, and
picks the cheapest option that never leaves a group empty-handed by accident.

## Goals

- Each group receives a real forward of the post the cluster points at
  (`https://t.me/<channel>/<id>`), so Telegram shows "Được chuyển tiếp từ …".
- A group that refuses the forward is skipped with a Vietnamese reason and the
  run moves straight on to the next group.
- Network faults keep today's behaviour: one retry, then the group stays
  `pending` for the next round.

## Non-goals

- No fallback to the old hidden-link message when the source channel blocks
  forwarding. The user chose to skip instead.
- No change to clustering, queues, countdowns, joining, or the UI form.
- No change to the stored cluster shape: `slot`, `link`, `round`, `phase`,
  `reason`.

## Constraints

- A channel with "restrict saving content" refuses every forward. Then every
  group of that cluster is skipped and nothing is sent. The user accepted this
  and asked that the cluster not be stopped for it.
- The post is fetched once per run, not once per group: the entity and the
  message id are resolved after connecting.
- A cluster whose loop makes no progress at all must not hammer Telegram: the
  next round still waits the normal gap.

## Approaches considered

1. **Forward only, stop on refusal.** Fewest lines, but one protected channel
   kills the whole cluster and the user sees nothing.
2. **Forward, fall back to the hidden link when refused.** Every group receives
   something, but the two kinds of groups look different and the heavyweight
   path is still there.
3. **Forward, skip the refusing group and continue.** Chosen by the user.
   Uniform: a group either shows a real forward or is marked skipped with a
   reason.

## Design

- `_forward_one` calls `client.forward_messages(entity, post_id, from_peer)`
  instead of `send_message`. The source channel is resolved once per run (after
  connect) together with the message id parsed from the cluster link.
- Telegram's refusals for forwarding map to `ForwardSkip` with a Vietnamese
  reason ("Nhóm này không cho chuyển tiếp."), which already marks the row
  `skipped` and continues the loop.
- `_forward_body`, `_forward_utf16`, `FORWARD_BLANK` and the
  `MessageEntityTextUrl` import are deleted.
- When a whole pass sends to nobody, the cluster keeps running: it rebuilds the
  round and waits the normal 150–180 s gap before the next attempt, so a
  protected channel produces a slow retry loop rather than a request storm.
  This replaces the current `passed == 0 → halt` branch.

## Stop and Bắt đầu (added 2026-12-28)

- **Dừng** keeps the progress rows on screen (sent/skipped/pending counters)
  and only pauses the cluster; the reason banner is cleared.
- "Chạy tiếp" and the separate "Bắt đầu lại" button are removed. A stopped
  cluster shows a single **Bắt đầu** on its card and in the edit form.
- **Bắt đầu** builds a fresh round of the whole saved list (every group
  `pending`, including groups sent or skipped before the stop) and starts from
  the top. An edited list is validated first and used instead of the saved one.
- Editing a stopped cluster loads the full saved list into the form, not just
  the pending rows.
- `POST /forward` accepts only `start` and `stop`; `continue` and `restart` are
  rejected as invalid actions.

## FloodWait hold (added 2026-12-29)

- `FloodWaitError` is an account-wide limit, unlike per-group
  `SlowModeWaitError`. It must never skip the current group, try the next group
  in the same pass, or rebuild the round.
- On `FloodWaitError` (authorization check, source resolution, join, forward or
  reconnect) the cluster holds: `running` stays true, `hold` is `"flood"`, the
  current group stays `pending` with no note, `reason` reads
  "Telegram yêu cầu đợi <span>. Cụm tự chạy tiếp khi hết đợi." and `next_in`
  counts the seconds down. No Telegram request is issued while holding.
- When the wait expires the run retries the exact same operation/group and
  continues the same round; nothing is rebuilt or sent twice. If Telegram asks
  again, the cluster holds again.
- **Dừng** cancels a hold immediately: the row stays `pending`, `hold`,
  `next_in` and `reason` are cleared, and the cluster is paused.
- `SlowModeWaitError` remains a single-group refusal: the group is skipped with
  its Vietnamese reason and the pass continues.
- UI: the card/detail chip reads "chờ Telegram", the countdown reads
  "chờ Telegram H:MM:SS" (or M:SS), the form says the cluster will continue on
  its own, and **Dừng** stays available.
- This replaces the skip-and-continue rule from `0f1885b`. In a real 30-group
  run a 30838 s FloodWait made that rule skip 28 groups in about 15 seconds,
  rebuild the round, and keep sending requests at a limited account.

## Left to the builder

- Exact Telethon error classes that mean "this chat refuses forwards"
  (`ChatForwardsRestrictedError`, `ChatAdminRequiredError`,
  `ChannelPrivateError`, plus the bare `RPCError` message).
- Whether the source channel resolution happens before the round loop or lazily
  on the first group.
