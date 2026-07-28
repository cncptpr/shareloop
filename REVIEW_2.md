# Review: REST → WebSocket Rewrite

## Overview

A thorough migration from REST to a single WS connection for all data operations.
The architecture is sound: a `WsDispatcher` routes named actions to handler functions,
a `SubscriptionRegistry` manages topic-based push updates, and the Flutter client
uses a `StreamProvider`/`SubscriptionManager` pattern for reactive data. The code
quality is generally good. Below are the specific findings, ordered by severity.

---

## 1. Stale REST auth handler — should be deleted

**File:** `server/src/handlers/auth.py`

This file still contains the complete old REST auth router (register, login,
refresh, verify, logout endpoints). It is **not** mounted in `main.py` (the
`app.include_router(auth.router)` line was removed), so it is dead code. A
new reader could be confused into thinking it is active.

**Files that should also be deleted (identical WS equivalents exist):**
- `server/src/handlers/seeding.py`
- `server/src/handlers/__init__.py` (empty, harmless)

The only legitimate survivor in `server/src/handlers/` is `images.py`, which
serves static image files via HTTP — that cannot go through WS.

---

## 2. Auth flow regression — no token refresh on startup, User stub

**File:** `app/lib/state/auth.dart` (`_fetchUser`)

The old REST code called `verify()` and, on 401, attempted a token refresh before
retrying. The new code skips this entirely: it reads the user ID from local
storage and constructs a `User` with `email: ''`, `lastOnlineAt: DateTime.now()`,
`createdAt: DateTime.now()`.

**Problems:**
- The `User` object returned is a **semantically broken stub** (empty email,
  fake timestamps). Any code reading `user.email` or `user.createdAt` gets
  garbage.
- If the stored token has expired, the client considers the user "authenticated"
  and will only discover the broken token when the first WS request returns an
  auth error. There is no automatic refresh attempt at startup.
- The `WsApiClient.refresh()` method *is* defined but **never called anywhere**
  in the client code.
- The client now relies on storing user ID locally as a separate value
  (`saveUserId` / `getUserId` / `deleteUserId` in `token_storage.dart`). This
  adds state that must be kept in sync with the token — easy to desync.

**Recommendation:** Either (a) call `auth:verify` via WS on startup to get the
real `User` object and attempt a `refresh` on failure, or (b) accept the stub
approach but document why and ensure no code reads the broken fields.

---

## 3. Dead notification system left behind

**Files:**
- `server/src/notifications/registry.py` (`NotificationRegistry`)
- `server/src/notifications/notify.py`

The old notification system still exists and is still wired up in `main.py`:
- `await registry.register(auth_subject, ws)` (line 243)
- `await registry.unregister(auth_subject, ws)` (line 324)

However, `notify_rent_request_participant` in `notify.py` is **never called**
from any WS handler. The WS renting handlers rely entirely on
`_broadcast_after_dispatch` + `SubscriptionRegistry.broadcast()` instead.

So the `NotificationRegistry` registration is wasteful: every connection is
tracked twice (once in `SubcriptionRegistry._connections`, once in
`NotificationRegistry._connections`), but nothing ever sends through
the old path.

**Recommendation:** Remove `NotificationRegistry` and `notify.py`. Remove the
`registry.register/unregister` calls from `main.py`.

---

## 4. `handle_logout` special-cased outside the dispatcher

**File:** `server/src/main.py:278-279`

```python
if action == "auth:logout":
    result = await handle_logout(msg_data, auth_user, db, auth_token_hash)
else:
    result = await ws_dispatcher.dispatch(action, msg_data, auth_user, db)
```

The logout handler needs `token_hash` (to delete the right DB session), which
the standard `WsHandler` signature does not pass. The inline special-case is
brittle — any future handler needing similar context would need the same
treatment.

A cleaner approach: make the dispatcher pass a context object (containing
`token_hash`, `conn_id`, etc.) instead of just `(data, user, db)`.

---

## 5. Docs out of date with implementation

**File:** `docs/WebSocket.md`

- **Line 29:** "The server expects this message within **5 seconds** of
  connecting." — The timeout was removed in commit 8d2f020. The WS loop now
  waits forever for the first message.
- **Lines 100-101:** `rent-requests:create` response says `RentRequestDetail`,
  but the actual handler (`handle_create_rent_request`) returns `{"id": result.id}`.
- **Lines 104-108:** `rent-requests:messages:send`, `rent-requests:offers:create`,
  `rent-requests:confirm-borrow`, `rent-requests:confirm-return` all say the
  response is `Message`/`RentOffer`/`RentRequestDetail`, but the actual handlers
  return `null` (they rely on `broadcast_after_dispatch` to push updates).

---

## 6. Inconsistent handler signatures in seeding

**File:** `server/src/ws/handlers/seeding.py`

```python
async def handle_get_info(data, user, db, **kwargs):
async def handle_seed(data, user, db, **kwargs):
async def handle_decline_seed(data, user, db, **kwargs):
```

These three handlers accept `**kwargs` which is never passed by the dispatcher.
The `WsHandler` type is `(dict, User|None, AsyncSession) -> Any`. This works
by accident but is inconsistent. Should be cleaned up.

---

## 7. Inconsistent data-fetch patterns in Flutter

- **`itemDetailProvider`** and **`rentRequestProvider`** use `StreamProvider`
  with subscription-based updates.
- **`myRentRequestsProvider`**, **`userProfileProvider`**, **`userItemsProvider`**,
  **`userRatingsProvider`** use `FutureProvider` with one-shot fetches and rely
  on manual `ref.invalidate(...)` for updates.

This means some screens get live push updates (chat, item detail) while others
require explicit invalidation (profile, user items, rating lists, rent request
list). This is not necessarily wrong, but it's inconsistent and may lead to
stale data if someone forgets to invalidate.

---

## 8. `_pendingKeys` set is redundant

**File:** `app/lib/state/websocket.dart:29`

```dart
final Map<String, Completer<Object?>> _pending = {};
final Set<String> _pendingKeys = {};
```

The `_pendingKeys` set mirrors the keys of the `_pending` map exactly. Every
insertion/removal is duplicated. The set could be eliminated by just checking
`_pending.containsKey(id)`.

---

## 9. Stale subscription state on auth failure

**File:** `app/lib/state/websocket.dart:147`

```dart
if (msg['status'] == 'error' || msg['status'] == 'timeout') {
    _authenticated = false;
}
```

On auth failure, subscriptions from the previous session are not cleaned up —
they stay registered in the `SubscriptionManager`. They're only resubscribed
on success. This can leave stale handlers in place if re-auth fails.

---

## 10. `uploadImage` in `item_form.dart` lives outside Riverpod

**File:** `app/lib/state/item_form.dart`

`uploadImage` is a standalone top-level function that calls
`AppConfig.wsApi!.uploadItemImage(...)`. It is called from UI code without
error handling or loading state. This predates the rewrite but remains
unclean.

---

## 11. Image upload via WS (base64 over WebSocket)

Uploading images as base64-encoded strings over a WS connection works but is
notably more expensive than direct HTTP upload (33% size overhead, no streaming,
blocks the WS channel). This predates the rewrite and is an acknowledged
trade-off, but worth documenting that it's the current approach.

---

## Summary

| Severity | Count | Key items |
|----------|-------|-----------|
| 🔴 Should fix | 4 | Dead REST handlers, auth regression (no refresh), dead notification system, docs outdated |
| 🟡 Should improve | 4 | Logout special-case, seeding **kwargs, inconsistent fetch patterns, redundant _pendingKeys |
| 🟢 Minor | 3 | Stale subscriptions on auth fail, uploadImage unmanaged, base64 image overhead |

The migration is structurally sound. The main concerns are the auth regression
(no refresh, broken User stub) and dead code that should be cleaned up.
