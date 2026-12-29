# Forward: one cluster, many accounts — design

**Date:** 2026-12-29
**Status:** approved by the user in conversation ("duyệt")

## Intent

The real use is five accounts pushing one post into the same 30 groups. Today
that means five separate clusters, five cards with the same link, five
countdowns and five buttons — the screen is unreadable and stopping "the job"
means finding and stopping five cards.

A cluster becomes the unit of the **job**: one post, one group list, many
accounts. Inside it every account still runs its own queue, round and
countdown, so one account's FloodWait, dead socket or ban never touches the
others. The user confirmed each account sends the whole 30-group list (option A),
not a split of the list.

## Goals

- One card per job: `Cụm #1 · 5 tài khoản`, the post link, combined progress,
  one Bắt đầu/Dừng, one Sửa, one Xoá.
- A per-account table inside the card: slot, sent/total, state, countdown,
  reason, and its own Dừng.
- Each account keeps its own round, progress, hold state and reason.
- Existing real data (five clusters sharing one link and one list) becomes one
  cluster with five accounts, keeping every account's sent/skipped counts.

## Non-goals

- No splitting the group list between accounts. Every account sends every group.
- No new "resume" verb: Bắt đầu still rebuilds a fresh round for the sessions it
  starts.
- No change to true-forward behaviour, joining, Vietnamese reasons or FloodWait
  hold semantics.

## Constraints

- One account belongs to at most one session, in at most one cluster.
- `POST /forward` keeps only `start`, `stop`, `status`, `check`, `remove`,
  `clear`.
- Migration runs once at startup and must be idempotent.
- Saving/sending a message is untouched: still a bare forward, no text.

## Approaches considered

1. **Keep one row per account, group cards by link in the UI only.** Cheapest,
   but the backend still has five independent jobs: stopping "the cluster" is
   five calls, adding a sixth account to an existing job is impossible, and the
   data model still says one account = one job.
2. **Cluster table + session table, run loop keyed by session.** One job row,
   N session rows, each session owning its round. Chosen: the existing run loop
   is already per-account and independent, so it only needs its key changed from
   cluster to session, and the UI can aggregate honestly.
3. **One cluster, one shared round, accounts take turns.** Halves the rounds and
   the table churn, but the cards then cannot show per-account progress, and an
   account's FloodWait would block the shared round.

## Design

### Data

- `forward_clusters(id, link, created)` — the job: post link only.
- `forward_sessions(id, cluster, slot, round, phase, reason)`,
  `UNIQUE(slot)` — one account in one job.
- `forward_group(session, key, link, title, state, note, at)` — the queue rows
  now belong to a session.

### Behaviour

- Bắt đầu on a cluster starts every session of it; each gets its own round from
  the cluster's list. Dừng stops every session of the cluster. Both keep visible
  progress. A single session can be stopped or started from its row.
- `_forward_run` and `_forward_one` keep their logic; they read and write rows by
  session id. FloodWait, network retry, skip and halt reasons stay per session.
- When a session finishes a pass it rebuilds a fresh round for itself from the
  cluster's list, independently of its siblings.
- Removing a cluster removes its sessions and their rounds.

### View

`forward_cluster(cid)` returns the aggregate (`link`, `done`, `total`, `skipped`,
`running`, `phase`, plus counts of sessions sending / holding / paused / done)
and `sessions: [...]` with each session's own fields, unchanged names.

### Panel

- Card: `Cụm #N · K tài khoản`, link, `X/Y nhóm`, a second line naming states
  (`3 phiên đang gửi · 1 chờ Telegram · 1 tạm dừng`), combined bar, buttons.
- Detail dialog: one row per account — `#43 · 11/30 · đang gửi · kế tiếp 2:14`,
  `#32 · 9/30 · tạm dừng · Tài khoản bị chặn gửi tin trong nhóm.` — each with
  Dừng/Bắt đầu for that account, then the combined group table.
- Form: tick several accounts creates **one** cluster with that many sessions
  (today it creates one cluster per account).

### Migration

Old rows are grouped by `(link, set of group keys)`. Each group becomes one
cluster (lowest old id) plus one session per old row, carrying its old round,
phase and progress. Old `forward_group` rows are re-pointed at the new session
ids. Running twice changes nothing.

## Testing

- Two sessions of one cluster send independently; one session's FloodWait leaves
  the other sending.
- Stopping one session leaves its sibling running; stopping the cluster stops all.
- A banned account pauses its session with the Vietnamese reason and the cluster
  still reports `running` while another session works.
- Migration of a five-cluster old DB yields one cluster, five sessions, and the
  same per-account sent counts (7/5/9/11/7 in the real data).
- Panel: one card with two `.fw-session` rows and one combined clock per state.
