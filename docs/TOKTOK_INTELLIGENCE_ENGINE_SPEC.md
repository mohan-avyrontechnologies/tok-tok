# Tok-Tok Intelligence Engine — Design Specification

**Written against the codebase at `485d665`. No code was changed.**

Every claim about current behaviour below was read out of the source, not
remembered. Line references are given where they matter.

---

## 1. Product goal

Tok-Tok should behave like an assistant that *listens to how people already
talk* and keeps track of what was agreed, without anybody filling in a form.

From a message, a voice note or a meeting recording it should work out: who
asked for what, who owes an answer, who accepted, what exactly they committed
to, by when, whether it happened, and who is still waiting. It should then
remind the right person at the right moment — and nobody else, and not twice.

The hard part is not detection. It is **restraint**: an assistant that turns
ordinary conversation into reminders is worse than one that does nothing,
because people switch it off and never switch it back on.

---

## 1a. Decisions taken

Settled by the product owner on 2026-10-01. Everything below this line
assumes them; where an earlier section disagreed it has been rewritten.

| # | Decision |
|---|---|
| 1 | An assignment creates an obligation **immediately**, before acceptance. State begins at `WAITING_FOR_RESPONSE` |
| 2 | Reply nudges: **after the asker's wait (4h default), then every 15 min, uncapped**. Both people hear it each time — B that somebody is waiting, A that there has been no reply. Stops on a reply from B or A calling it off. Revised 2026-10-28; see §8.1 |
| 3 | Assist is **on by default for groups too**, with nothing ever assigned to anybody who was not named and a promise in a group owed to nobody. `assist_enabled = false` is still the per-conversation off switch. Revised 2026-10-28; see §13 of the verification doc |
| 4 | Completion is **manual or detected**. An unrelated message must never complete anything |
| 5 | **Observe and notify only.** Tok-Tok never sends a message on anybody's behalf. Outbound is a separate future feature |
| 6 | Ordinary conversation produces **zero** obligations, reminders and notifications. A core regression test, not an aspiration |
| 7 | Architecture must accommodate Hindi and Telugu input. **Assistant output stays English.** Regional language is not a reason to delay the core |
| 8 | **No new retention policy.** Current recording and storage behaviour is preserved; retention is a future decision |

---

## 2. Current architecture

```
message sent
  → POST /v1/conversations/{id}/messages          (messages/router.py:102)
  → enqueue(PUSH_MESSAGE)
  → enqueue(READ_FOR_COMMITMENTS)
       ↓ worker: tasks/assist.py
  close_watches(conversation, sender)              free SQL
  assist_is_on(conversation)?                      free
  already in message_intents?                      free, unique index
  triage(body)                                     free, regex
  llm.extract(COMMITMENT_SCHEMA)                   one model call, rarely
  confidence ≥ MIN_CONFIDENCE (0.7)?
  → ReplyWatch + Reminder    |  → two Reminders (promise + follow_up)
```

**The ordering is the feature.** Every stage before the model is free and
discards most of what reaches it. That design is sound and the new engine
should keep it exactly.

**Reminder firing** — `sweep_due_reminders`, arq cron, every minute,
`run_at_startup=False`, `max_tries=1`. A `last_fired_at` guard means a one-off
fires **once**, not every minute. There is no repeat, no escalation, no
backoff today.

---

## 3. New requirements, as deltas

| # | Requirement | Today |
|---|---|---|
| R1 | Detect **assignment** ("Please do X by Y") | 🔴 not detected at all |
| R2 | Detect **acceptance** ("Yes, I'll do it") | ⚠️ read as a bare promise; the link to the assignment is lost |
| R3 | Detect **completion** ("Done", "Finished it") | 🔴 nothing |
| R4 | Track **assigner** alongside responsible person | ⚠️ only via two separate reminders |
| R5 | **Repeating** reply reminders (15–30 min) | 🔴 one reminder at +3h, never repeated |
| R6 | **Multiple assignees** from one message | 🔴 impossible — see §9 |
| R7 | **Recordings** as a commitment source | 🔴 `action_items` extracted, never used |
| R8 | A **single object** a human can look at and see state | 🔴 state is spread over 3 tables |
| R9 | Reminder **policy** — caps, escalation, stop conditions | 🔴 none |

---

## 4. Example 1 — complete state machine

> A → B: *"Please complete this task by tomorrow at 11:00 AM."*

### What happens today

**Nothing.** I traced it through `core/commitments.py:109`:

- `"?" in text` → false
- `_INTERROGATIVE` matches only sentence-**initial** `who|what|…|should`. The
  sentence starts with "Please" → no match
- `_NUDGE` (`any update|thoughts|status`) → no match
- `_COMMITMENT` is **first-person only** (`i'll|i will|let me|…`) → no match

`triage()` returns an empty set, the message never reaches the model, and no
intent row is written. **Example 1 fails at step 1.** This is the single most
important finding in this document.

### Proposed state machine

```
          A: "Please complete this task by tomorrow 11 AM"
                            │
                   ASSIGNMENT detected
                            ▼
   ┌─────────────────────────────────────────────┐
   │ Obligation                                  │
   │ assigner=A  owner=B  task="complete this"   │
   │ deadline=tomorrow 11:00  state=AWAITING_ACK │
   └─────────────────────────────────────────────┘
          │                        │
   B stays silent            B: "Yes, I will do that by 11 AM"
          │                        │
          ▼                        ▼
   reply nudges to B        state=ACCEPTED, promise_text recorded
   (policy §8.1)            reply nudges STOP
          │                        │
          │                        ▼
          │                 pre-deadline reminders to B  (§8.2)
          │                 pre-deadline brief to A      (§8.3)
          │                        │
          │              ┌─────────┴─────────┐
          │       B: "Done"              deadline passes
          │              │                   │
          │              ▼                   ▼
          │        state=COMPLETED      state=OVERDUE
          │        all reminders stop   B nudged, A informed (§8.4)
          ▼
   after N nudges → state=UNACKNOWLEDGED, A informed
```

### States

`PROPOSED → AWAITING_ACK → ACCEPTED → COMPLETED`
with branches to `DECLINED`, `OVERDUE`, `CANCELLED`, `UNACKNOWLEDGED`,
`REASSIGNED`.

---

## 5. Example 2 — complete state machine

> A records a project explanation naming B (frontend), C (database),
> D (deployment), and shares it with all three.

### What happens today

The recording is transcribed, diarised, summarised and **`action_items` are
extracted** — `[{what, who, due}]` on the row. Then nothing. I grepped for
`action_items` across `modules/assist` and `toktok_worker`: **no hits.** They
are display data only.

Separately, even as *messages* this would fail: `_other_member`
(`assist/service.py:324`) returns `None` for any conversation whose
`type != "direct"`, so a group produces no watches and no promises regardless
of `assist_enabled`.

### Proposed

One recording → **three independent obligations**, one per named person, each
with its own state, deadline and reminder schedule. The recording is the
shared `source`; nothing else about them is shared.

```
Recording (source)
├── Obligation  owner=B  task=frontend    state=AWAITING_ACK
├── Obligation  owner=C  task=database    state=AWAITING_ACK
└── Obligation  owner=D  task=deployment  state=AWAITING_ACK

B replies "frontend by Friday" → B: ACCEPTED, deadline=Friday
C silent                       → C: AWAITING_ACK, nudged per §8.1
D says "deployed"              → D: COMPLETED, reminders stop
```

A sees one roster view:

```
B → Frontend    → Accepted · Friday
C → Database    → Waiting for reply · nudged 2×
D → Deployment  → Completed
```

**Resolving a name to a person** is the hard part, and Tok-Tok already has the
machinery: `ai_router`'s resolver matches names across scripts using metaphone
(`jellyfish`) and transliteration (`unidecode`), with an explicit "ask rather
than guess" rule. The engine must reuse it, and must create **no** obligation
for an unresolved name — an obligation assigned to nobody is worse than none.

---

## 6. Commitment / obligation data model

One table, `obligations`, replacing the role currently split across
`reply_watches` and three reminder types.

| Column | Type | Notes |
|---|---|---|
| `id` | ULID | |
| `kind` | enum | `assignment · question · promise · information` |
| `state` | enum | see §7 |
| `task` | text | what, in the words used |
| **People** | | |
| `assigner_id` | FK user, null | who asked. Null for a self-promise |
| `owner_id` | FK user | who is responsible. **Never null** |
| `waiting_ids` | FK user[] | who should be told the outcome |
| **Provenance** | | |
| `source_kind` | enum | `message · recording · document` |
| `source_id` | ULID | the message or recording |
| `conversation_id` | FK, null | |
| `evidence` | JSONB | quoted text + offsets that justified each transition |
| **Time** | | |
| `deadline_at` | tz-aware, null | |
| `deadline_text` | text, null | "tomorrow 11 AM" as said — never reformatted |
| `accepted_at`, `completed_at`, `cancelled_at` | tz-aware, null | |
| **Reminders** | | |
| `reminder_policy` | enum | which schedule in §8 applies |
| `reminder_count` | int | fired so far |
| `next_reminder_at` | tz-aware, null | null = nothing scheduled |
| `escalated_at` | tz-aware, null | when the assigner was told |
| **Audit** | | |
| `confidence` | float | |
| `created_at`, `updated_at` | | |

Plus `obligation_events` — an append-only log of every transition with its
evidence. Not optional: when somebody asks *"why did Tok-Tok nag me about
this"*, the answer must exist. This extends the principle already stated in
`assist/service.py`: *"Nothing happens invisibly."*

### Why one table rather than keeping three

`reply_watches` and the three reminder types model **three views of one
thing**. Example 1 is a single obligation that passes through "awaiting a
reply", "promised", and "overdue" — today that is a watch plus two reminders
with no column linking them, which is why "B accepted the thing A assigned"
cannot be expressed at all.

`reminders` stays, unchanged, for **what a person asked for themselves**
("remind me to call mum"). Those are not obligations and should not acquire an
assigner, an owner and an escalation path.

---

## 7. State transitions

### The canonical lifecycle

```
          ASSIGNMENT detected
                 │
                 ▼
     ┌────────────────────────┐
     │  WAITING_FOR_RESPONSE  │◄── nudges: +20m, +50m, +80m, +110m (max 4)
     └────────────────────────┘
          │        │        │
   accepts│  declines│  4 nudges, silence
          │        │        │
          │        ▼        ▼
          │   DECLINED   UNACKNOWLEDGED ── assigner told once, nudging stops
          │
          ▼
     ┌──────────┐   reply carries an explicit commitment
     │ ACCEPTED │──────────────────────────────┐
     └──────────┘                              │
          │ deadline inherited from assignment │
          ▼                                    ▼
     ┌─────────────────────────────────────────────┐
     │                 PROMISED                    │
     │  owner has committed; deadline is firm      │
     └─────────────────────────────────────────────┘
                        │
            sweep: deadline within 24h
                        ▼
     ┌─────────────────────────────────────────────┐
     │                 DUE_SOON                    │
     │  reminders to owner (§8.2), one to assigner │
     └─────────────────────────────────────────────┘
             │                           │
    completion stated/marked     deadline passes
             │                           │
             ▼                           ▼
       ┌───────────┐              ┌───────────┐
       │ COMPLETED │              │  OVERDUE  │── nudges +15m, +2h, +1d
       └───────────┘              └───────────┘        (max 3)
                                       │   │
                            completion │   │ 3 nudges, silence
                                       ▼   ▼
                                COMPLETED  ABANDONED
                                           (visible, silent)

   CANCELLED  ── reachable from any live state, by assigner or owner
   REASSIGNED ── closes this obligation, opens a new one for the new owner
```

### ACCEPTED versus PROMISED

Both exist because the replies differ, and the difference matters to what is
reminded about.

| Reply | State | Deadline from |
|---|---|---|
| *"Ok"*, *"Will do"*, *"Sure"* | `ACCEPTED` | inherited from the assignment |
| *"Yes, I'll do it by 11 AM"* | `PROMISED` | **stated by the owner** |
| *"Ok"* then later *"by Friday"* | `ACCEPTED` → `PROMISED` | the later message |

In Example 1 B says *"Yes, I will do that task by tomorrow at 11 AM"* — one
message carrying both, so it goes `WAITING_FOR_RESPONSE → PROMISED` directly.
`ACCEPTED` is not skipped as a concept; it is passed through in the same
transaction, and the event log records both.

An `ACCEPTED` obligation whose assignment carried no deadline has nothing to
remind about and sits until completed or cancelled. That is correct: an
agreement with no "by when" is not something to nag about.

### DUE_SOON is swept, not computed

It is derived from `deadline_at`, so it could be a query rather than a column.
It is a stored state because the transition is the thing that **schedules the
reminders** — and a state the UI can filter on cheaply beats a date comparison
repeated on every list render. The cost is one write per obligation as it
enters the window, which is one row per obligation per lifetime.

### Full transition table

| From | Event | To | Side effect |
|---|---|---|---|
| — | assignment detected | `WAITING_FOR_RESPONSE` | schedule nudges §8.1 |
| — | self-promise detected | `PROMISED` | schedule §8.2 |
| `WAITING_FOR_RESPONSE` | acceptance, no deadline | `ACCEPTED` | stop nudges |
| `WAITING_FOR_RESPONSE` | acceptance + deadline | `PROMISED` | stop nudges, schedule §8.2/8.3 |
| `WAITING_FOR_RESPONSE` | decline | `DECLINED` | stop all, inform assigner |
| `WAITING_FOR_RESPONSE` | 4 nudges, silence | `UNACKNOWLEDGED` | inform assigner **once** |
| `WAITING_FOR_RESPONSE` | unrelated reply | *no change* | **nothing** |
| `ACCEPTED` | deadline stated later | `PROMISED` | schedule §8.2/8.3 |
| `ACCEPTED`/`PROMISED` | within 24h of deadline | `DUE_SOON` | schedule §8.2, one to assigner §8.3 |
| `DUE_SOON` | completion stated or marked | `COMPLETED` | stop all |
| `DUE_SOON` | deadline passes | `OVERDUE` | nudge owner, inform assigner §8.4 |
| `OVERDUE` | completion | `COMPLETED` | stop all |
| `OVERDUE` | 3 nudges, silence | `ABANDONED` | stop nudging, stay visible |
| any live | cancelled by assigner or owner | `CANCELLED` | stop all |
| any live | reassigned | `REASSIGNED` | close; open a new obligation |

### The row that carries the most weight

`WAITING_FOR_RESPONSE + unrelated reply → no change`.

Today `close_watches` (`assist/service.py:94`) closes a watch on **any**
message from the awaited person. Correct for a question, wrong for an
assignment: *"sorry, in a meeting"* would mark a task accepted. The engine
must close only on a reply the model judges to be **about this obligation**,
and when unsure must leave it open. An obligation wrongly left open costs one
more nudge; one wrongly closed loses the work silently.

The same rule protects completion (decision 4): an unrelated message never
completes anything. Only an explicit completion statement above threshold, or
a person tapping Done, moves an obligation to `COMPLETED`.

---

## 8. Reminder policy

Four distinct schedules. The user asked for 15–30 minute nudges; that is right
for a short window and catastrophic as a steady state, so every schedule below
is bounded and every one has an explicit stop.

### 8.1 Awaiting a reply or acknowledgement

| | |
|---|---|
| First | after the **asker's** wait — `users.reply_wait`, **4h** by default |
| Then | every **15 min** |
| Cap | **none** |
| Audience | **both**, every time, in opposite sentences |
| Stops on | any message from B, A tapping "Stop asking", cancellation |
| Quiet hours | 21:00–08:00 local — deferred, never dropped |

*Why:* most questions are answered in minutes and should produce no reminder
at all, which is why the first nudge is not immediate.

Three things here were revised on 2026-10-28, and each had shipped as written
above.

**Twenty minutes was too soon, and it was the wrong person's setting.** B is
being chased about a message they may not have finished reading, so the delay
belongs to A — it is A's patience being spent. Read off B it would be the
opposite of a setting: B could switch off their own chasing and A would never
learn the question had gone nowhere.

**The cap was silence dressed as restraint.** Four nudges over two hours and
then nothing for ever loses the question. The common case is not somebody
refusing — it is somebody who read it on a bus. The exits are a reply or A
calling it off, both of which are a decision rather than a counter running
out.

**Escalating once to A was the worst part.** A asked, heard nothing for two
hours, got one message, and then nothing ever again — so the usual outcome was
A assuming it had been handled. A now hears every time, in their own sentence:
B is told somebody is waiting for their reply, A is told there has been no
reply. Same row, opposite readings.

### 8.2 Promise, before the deadline — to the owner

| | |
|---|---|
| Schedule | at **24h**, **2h** and **15 min** before, whichever fit |
| Cap | 3 |
| Short deadlines | under 20 min away → **one** reminder only |
| Stops on | completion, cancellation |

*Why:* three touches at widening distance match how people actually plan.
The 20-minute floor already exists today as `MIN_SPLIT` and is good.

### 8.3 Promise, before the deadline — to the assigner

| | |
|---|---|
| Schedule | **one** reminder at 2h before |
| Content | *"B has this due soon"* + the task |
| Recorded by | `obligations.waiting_lead_at`, cleared when the deadline moves |
| Stops on | completion, cancellation |

*Why:* the assigner needs to know it is coming, once. More than one makes
Tok-Tok a nag about somebody else's work.

Built on 2026-10-28, and until then this section described an intention
rather than the code: `Policy.assigner_lead` existed and nothing read it. So
a promise with a time on it produced three reminders on B's phone and silence
on A's. Also applies to a promise made in a chat, which has no assigner —
`owed_to` carries the one other person in a direct conversation, and a
promise made to a room is owed to nobody.

### 8.4 Overdue

| | |
|---|---|
| Owner | at **+15 min**, then **+2h**, then **+1 day**, then every **15 min** |
| Assigner | **one**, when the deadline passes |
| Cap | **none** |
| Stops on | completion, cancellation |

*Why:* three widening touches are the shape of the first day, and after that
it is the same fifteen minutes everything else is chased on, measured from
the last nudge so a task a week late is due in fifteen minutes rather than a
week ago.

Revised 2026-10-28. The cap was 3, on the reasoning that an overdue task
ignored three times is a conversation to have with a person rather than a
notification to repeat. True of work somebody else assigned and chased, and
false of the common case — work the person still means to do and has lost
track of — where the product went quiet at exactly the moment it was most
needed. `Policy.max_overdue_nudges` is kept as a field so a deployment can
put the silence back, and the `ABANDONED` ending with it.

When it is finally done, A is told. That was the other thing missing: an
assistant that says "no reply from Hari yet" every fifteen minutes and
nothing when he replies only ever brings bad news.

### Cross-cutting

- **Deduplication**: one notification per obligation per 15 minutes, whatever
  triggered it. Five obligations from one recording must not produce five
  simultaneous pushes — collapse into *"3 things need your reply"*.
- **Quiet hours** defer; they never drop. A missed deadline still exists at
  08:00.
- **Global cap**: at most **6** obligation notifications per person per day.
  Beyond that, one digest. This is the backstop against every other rule being
  wrong at once.
- All intervals live in one config object, tunable without a deploy.

---

## 9. Multi-person tracking

**This is currently impossible, and the reason is one method.**
`_other_member` (`assist/service.py:324`) returns `None` unless the
conversation is `direct` **and** has exactly one other member. Groups
therefore never produce watches or promises even with `assist_enabled = true`.

Required:

| Case | Handling |
|---|---|
| A → B | owner = B |
| A → B, C, D, one task | ask the model **who** it is for; if unresolved, create none |
| A → group, named assignments | one obligation per named person |
| One message, several tasks | several obligations, same source |
| Different deadlines per person | independent `deadline_at` |
| One completes, others pending | states are independent by construction |
| Name resolves to nobody | **no obligation**; surface "couldn't tell who" to the author |

### When tracking is allowed to happen at all (decision 3)

Group default stays **off** (`assist_is_on`, `service.py:75`) — *"a group is
where a casual aside becomes a tracked commitment in front of other people."*
That reasoning holds and gets stronger with assignments.

With one carve-out, and it turns on *consent*, not on conversation type:

| Situation | Tracking |
|---|---|
| Direct chat | **on** by default (unchanged) |
| Ordinary group chat | **off** until somebody enables Assist |
| Group chat, Assist enabled | on — assignments, promises, replies |
| **Recording explicitly shared with named people** | **on, for those recipients** |
| Recording merely visible in a group | off |

The distinction is that sharing a recording with B, C and D is a deliberate
act aimed at named people — the user has already decided these three should
deal with it. A message landing in a group is not.

So the recording pipeline may create obligations for its explicit recipients
**without** switching tracking on for the conversation, and must not change
`assist_enabled` as a side effect. Somebody who shares one recording has not
asked for every future aside in that group to be tracked.

---

## 10. AI extraction architecture

Keep the funnel; widen the gate and add a stage.

```
1  Cheap rejects   length < 8, no verbs, emoji-only          free
2  Triage regex    assignment | question | commitment |
                   completion | cancellation                  free   ← WIDEN
3  Context fetch   open obligations in this conversation      free   ← NEW
4  Model call      one call, schema below                     paid
5  Confidence      per-kind thresholds                        free   ← CHANGE
6  Resolution      names → users via ai_router resolver       free
7  Reconcile       new obligation, or transition an existing  free   ← NEW
```

**Stage 3 is the structural addition.** Today each message is read in
isolation, which is why acceptance cannot be linked to an assignment. The
model must see *"B has an open obligation from A: complete this task by
tomorrow 11:00"* to judge "Yes, I will do that by 11" as an acceptance of it
rather than a free-floating promise.

### Triage additions

```python
_ASSIGNMENT  = please|can you|could you|will you|need you to|
               make sure you|assign(ed)? to you|over to you|
               you (?:need|have) to|kindly
_COMPLETION  = done|finished|completed|sent|shipped|deployed|
               it's live|have (?:sent|finished|completed)
_CANCELLED   = never mind|cancel|no longer needed|drop it|ignore
```

`_ASSIGNMENT` is what Example 1 needs and what is missing today.

### Schema

Replace the current `enum: ["none","reply_required","promise"]` with:

```json
{ "kind": "none|assignment|question|acceptance|promise|completion|cancellation",
  "confidence": 0.0,
  "task": "",
  "assignee_name": null,
  "deadline_text": null,
  "deadline_at": null,
  "relates_to_obligation_id": null,
  "evidence_quote": "" }
```

`evidence_quote` is required and must be **verbatim from the message**. A
model that cannot quote the words it relied on did not find them, and the
quote is what makes the audit trail real.

### Confidence, per kind

| Kind | Threshold | Why |
|---|---|---|
| `completion` | **0.60** | cheap if wrong — stops reminders, never creates one |
| `question` | 0.70 | as today |
| `acceptance` | 0.75 | links two things; wrong links are confusing |
| `assignment` | **0.85** | creates an obligation for *someone else* |
| `promise` | 0.80 | creates reminders for the speaker |

One threshold for all five is wrong: the cost of a false positive differs by
an order of magnitude between "stopped reminding" and "told B they owe A work
they were never asked for".

### Things that must never produce an obligation

Hypotheticals (`if/unless/maybe` — already handled), past-tense completed work
(*"I sent it yesterday"*), quoted or forwarded text, questions the sender asks
themselves, and anything inside a message the sender later deleted.

---

## 11. Recording intelligence pipeline

Unchanged up to `ready` — **original stored first, verified by `head_object`,
AI only after.** That rule is load-bearing and stays.

```
recording → storage → transcript → speakers → summary → key points
                                                   │
                                            action_items   ← exists today
                                                   ▼
                                     NEW: resolve names → obligations
```

Today `action_items` is `[{what, who, due}]` where `who` is whatever the
transcript called them — *"Speaker 2"* when nobody said a name. The new stage
must:

1. Resolve `who` to a real user, via the same resolver, scoped to the people
   the recording was shared with.
2. Create **one obligation per resolved person**.
3. Create **none** for `Speaker 2` or an unresolved name — and tell the owner
   of the recording that it could not tell who, which is far better than
   assigning work to a label.
4. Treat the recording as `source_kind = "recording"`, so the obligation links
   back to the audio and the moment in it.

Voice notes and documents reuse the same stage later; nothing about it is
recording-specific.

---

## 12. Personal Notes / UI proposal

### The current model is not sufficient

Seven views — Today, Overdue, Upcoming, Follow-ups, Promises, Recurring,
Completed — all derived from `reminders`, which has no concept of an assigner.
It can show *"you promised X"* and cannot show *"B owes you X"*. Example 2's
roster view is impossible.

Two further problems found: `Recurring` keys off `recurrence != null` while a
`type == "recurring"` also exists and can disagree (the code says so); and the
Follow-ups and Promises empty states still read *"That part is still being
built"*, which stopped being true when the assist engine shipped.

### Proposed: four views, not seven

| View | Contains | Answers |
|---|---|---|
| **Today** | due today + overdue + unanswered | "what needs me now" |
| **Mine** | obligations where `owner = me` | "what I owe" |
| **Theirs** | obligations where `assigner = me` | "what I'm waiting on" |
| **Done** | completed + cancelled, 30 days | "what happened" |

Reminders I set for myself live in **Today** and **Mine** alongside the rest —
a person does not care which table a thing came from.

**Theirs** is the view Example 2 needs, and it is the one thing today's UI
cannot express at any cost.

Each row shows: task · the other person · state · deadline · a tap-through to
the message or recording it came from. State is a word, not a colour alone:
*Waiting for reply · Accepted · Overdue · Done*.

Upcoming/Recurring fold into Mine with a date; Follow-ups and Promises become
`state` filters rather than top-level views. **Seven navigational choices for
what is really one list is the current UI's real problem.**

---

## 13. Notification architecture

**Observe and notify only (decision 5).** Tok-Tok never sends a message to
anybody on the user's behalf. Every output below goes to a Tok-Tok user about
their own obligations: work they owe, work they are owed, deadlines
approaching, and people waiting on them.

That boundary is worth stating in the architecture rather than only in a
decision log, because the tempting feature — *"B hasn't replied, shall I
chase them?"* — is one line of code away from here and a different product
with different trust requirements. It is explicitly out of scope.


```
obligation sweep (1/min, same cron)
  → due reminders
  → per-person dedup window (15 min)
  → quiet hours check (defer, never drop)
  → daily cap check (6, then digest)
  → push (FCM) + socket event + in-app
```

Needed on top of today:

- **A dedup key** per person per window. Today `push_message` and the reminder
  sweep can both fire within seconds and neither knows about the other.
- **Collapsing**: *"3 things need your reply"* rather than three pushes.
- **Actionable notifications** — "Done" and "Snooze" as notification actions.
  Completion detection is worth little if acting on it requires opening the
  app and typing.
- **Web has no push at all** (no service worker, no Firebase). Everything above
  is Android-only until that changes.

---

## 14. Current implementation audit

### Works, and should be kept

- **The funnel.** `close_watches → assist_is_on → already-read → triage →
  model` with everything cheap first. Correct and should be preserved exactly.
- **Idempotency.** Unique index on `message_intents.message_id`: a retried
  job cannot pay twice or double-create.
- **Auditability.** Every intent recorded, *including* `kind=none` and
  low-confidence ones.
- **Assist defaults.** `NULL` = on for direct, off for groups.
- **Promise pairing.** Owner reminded before, waiter after; `MIN_SPLIT`
  collapses the pair when the deadline is close. The *shape* is right.
- **Sweep hygiene.** `run_at_startup=False`, `max_tries=1`, `last_fired_at`
  guard — no notification loop today.
- **Recording pipeline.** Original-first, `head_object` verified, retry,
  stranded-upload recovery.
- **Name resolution.** Cross-script matching that asks rather than guesses.

### Partially works

- **Reply watches.** Created and closed, but close on *any* message from the
  awaited person. One nudge at +3h, never repeated.
- **Promises.** Detected first-person only; no link to a preceding assignment;
  no completion detection, so reminders stop only when the deadline passes.
- **Reminder types.** Eight exist in the vocabulary; `db/models.py` states
  plainly that *"the engine that acts on those differences does not exist
  yet."* Only `reply_required`, `promise` and `follow_up` are created.
- **Personal Notes.** Renders what exists; cannot express an assigner.

### Must change

| Thing | Why |
|---|---|
| `triage()` | no assignment, completion or cancellation patterns |
| `COMMITMENT_SCHEMA` | 3 kinds; needs 7 plus evidence and a relation |
| `MIN_CONFIDENCE` | one threshold for differently-costly mistakes |
| `_other_member` | makes multi-person tracking impossible |
| `close_watches` | closes on any message, not a relevant one |
| Reminder scheduling | no repeat, cap, escalation or dedup |
| Personal Notes | seven views that cannot express "theirs" |

### Missing entirely

Assignment detection · acceptance linking · completion detection ·
cancellation · reassignment · multi-assignee · recordings→obligations ·
escalation · quiet hours · dedup · daily caps · an obligation audit log ·
web push.

---

## 15–19. Changes by layer

### 15. Database

```
NEW  obligations          (§6)
NEW  obligation_events    append-only transition log
KEEP reminders            self-set reminders only
KEEP message_intents      add: obligation_id, evidence_quote
MIGRATE reply_watches     → obligations(kind=question), then drop
```

`reply_watches` has a documented reason for never expiring — *"a watch that
deleted itself would take the only record of the unanswered question with
it."* Carry that into `UNACKNOWLEDGED`: stop nudging, never delete.

All new NOT NULL columns need `server_default` then dropped — twice now
alembic has generated migrations that would fail on a populated table.

### 16. API

```
GET    /v1/obligations?role=mine|theirs&state=…
GET    /v1/obligations/{id}            with its event log
POST   /v1/obligations/{id}/complete
POST   /v1/obligations/{id}/cancel
POST   /v1/obligations/{id}/snooze
POST   /v1/obligations/{id}/reassign
PATCH  /v1/obligations/{id}            deadline, task
GET    /v1/recordings/{id}/obligations
```

Manual override everywhere. The model will be wrong sometimes and a person
must be able to say so in one tap — that is also the best training signal
available.

### 17. Workers

- `read_for_commitments` → `read_for_obligations`: fetch open obligations for
  context, reconcile rather than only create.
- **New** `extract_recording_obligations`, after transcription.
- `sweep_due_reminders` → `sweep_obligations`: multi-stage schedules,
  escalation, caps, quiet hours, dedup.
- **New** `sweep_overdue`, hourly: `ACCEPTED` past deadline → `OVERDUE`.

### 18. Web

Four views (§12); an obligation detail with its event log; a roster on the
recording detail; inline state controls in the conversation; **a service
worker and Firebase**, without which none of the notification design exists
on web.

### 19. Android

The same four views; notification actions ("Done", "Snooze") — which is where
this feature mostly lives on a phone; a roster on the recording detail; an
obligation chip under the message that created it.

---

## 20. Test plan

**Pure logic** — triage over a corpus of real messages, with a **negative
corpus** of ordinary conversation that must produce nothing. Confidence
thresholds. The full transition table, every edge.

**Integration** — Example 1 end to end; Example 2 with three assignees
diverging; a reply that is not an acceptance must not close an assignment;
completion stops reminders; cancellation stops reminders; a retried job
creates nothing twice.

**Reminder policy** — nudge caps, escalation fires once, quiet hours defer and
then deliver, dedup collapses, daily cap produces a digest.

**The test that matters most:** a realistic conversation with no commitments
in it produces **zero** obligations and **zero** notifications. Everything
else is a feature; this one is whether people keep the app switched on.

---

## 21. Migration strategy

Four phases, each shippable and reversible:

1. **Model** — `obligations` + events, written alongside the existing path,
   read by nothing. Compare outputs in logs for a week.
2. **Read** — new API and the four views, behind a per-user flag. Old path
   still writes.
3. **Switch** — obligations become authoritative; backfill `reply_watches`;
   old reminder types stop being created.
4. **Remove** — drop `reply_watches` once nothing reads it.

No big-bang cutover: the engine's failure mode is wrong notifications to real
people, and that needs a week of watching before it is trusted.

---

## 22. Risks and edge cases

| Risk | Mitigation |
|---|---|
| **False assignments** — the worst outcome | 0.85 threshold, required evidence quote, one-tap dismissal |
| **Notification fatigue** | caps, dedup, daily ceiling, quiet hours |
| **Cost** — more messages reach the model | triage still rejects most; context fetch is free |
| **Ambiguous names** | create nothing, tell the author |
| **Timezones** | deadline stored with the zone it was said in, as reminders already do |
| **Deleted messages** | obligation cancels with its source |
| **Model disagreeing with itself** | transitions are append-only; state never silently rewrites |
| **Someone leaves the group** | obligation survives, surfaces as orphaned |
| **Language** | triage regex is English-only today; Hindi and Telugu assignments will be missed until the model stage covers them |

---

## 23. Decisions, and what is still open

All eight questions in the previous draft were answered on 2026-10-01 and are
recorded in §1a. What they settled, and what each one closed off:

| Question | Decision | Consequence |
|---|---|---|
| Obligation before acceptance? | **Yes** | `WAITING_FOR_RESPONSE` is the entry state; A can see B's silence |
| Nudge cadence | **+20m, ×30m, max 4, then escalate once** | §8.1; bounded by construction |
| Groups | **Off by default; explicit recording shares exempt** | §9; consent decides, not conversation type |
| Completion | **Manual or detected; never by an unrelated message** | §7's protective row |
| Outbound messages | **Never** | §13; observe and notify only |
| Ordinary conversation | **Zero of everything** | §20's first test |
| Language | **Design for Hindi/Telugu input; English output** | Triage stays English; the model stage carries the rest |
| Retention | **No new policy** | Current storage behaviour untouched |

### Still open, and not blocking

These need answers eventually; none of them changes the data model or the
rollout order, so implementation can begin without them.

1. **Web push.** There is no service worker and no Firebase on web, so every
   notification in §8 is Android-only. Not a blocker — the obligation views
   work without push — but "waiting for a reply" is much weaker when it only
   appears if you happen to look.

2. **Tuning the cadence against reality.** +20/30×4 is a considered guess.
   The config object exists so this can be changed from observed behaviour
   rather than argued about now.

3. **Hindi and Telugu triage.** Decision 7 says design for it, do not block on
   it. In practice v1 will catch non-English assignments only when the message
   also trips an English pattern or reaches the model another way. Worth
   measuring before investing in regional regex.

4. **Whether `ABANDONED` should ever reopen.** Currently terminal-but-visible.
   If somebody completes an abandoned task a month later, should it become
   `COMPLETED`? I would say yes and have not specified it.

5. **Retention**, deferred by decision 8. Completed obligations accumulate
   indefinitely. Not urgent; worth revisiting before the first customer with
   a year of history.
