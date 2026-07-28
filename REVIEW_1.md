# Review 1: REST → WebSocket Rewrite

Commits reviewed: `f8c7ef5..54989a7` (4 commits)

---

## 1. Auth Flow

### Duplication of auth logic between inline handler and `ws/handlers/auth.py`

The most significant issue in the rewrite. The WebSocket endpoint in `server/src/main.py:208–247` contains an **inline auth handler** that duplicates the token-verification logic that also lives (or should live) in `ws/handlers/auth.py`. Specifically:

- **`main.py:213–242`** does its own `hash_token()`, DB query for `Session`, DB query for `User`, all inline with local imports (`from src.auth.tokens import hash_token`, `from src.db.models import Session as SessionModel`).
- **`ws/handlers/auth.py:handle_verify`** (line 141) does the same thing via `require_user(user)` — but is never called during the connection-auth flow.

This means:
1. If the auth-verification logic ever changes (e.g. session revocation, token format), it must be updated in **two places**.
2. The inline version uses local imports inside the `while True` loop body — these are re-resolved on every auth message, which is a minor inefficiency and a code smell.

**Recommendation:** Extract the inline auth block into a dedicated function (e.g. `_authenticate_ws(conn_id, token, db) -> User | None`) and call it from both the inline handler and potentially from `ws/handlers/auth.py`. Or, have the inline handler call the same `handle_verify` function.

### `auth:verify` is registered but only useful post-auth

`auth:verify` (`ws/handlers/auth.py:141`) is registered in the dispatcher (`ws/handlers/__init__.py:40`). After the WS rewrite, it's functionally equivalent to "am I authenticated?" — it returns the current user if the connection is authenticated, or 401 if not. This works, but:

- It requires the user to be already authenticated at the WS level (the `auth_user` must be set). This is fine.
- It's a good safety net. **No issue here**, but worth noting the verify step that REST had (a separate HTTP call to validate tokens) is now implicitly handled by the `auth` message on the WS connection. This is correct.

### `handle_login` doesn't validate with Pydantic

`ws/handlers/auth.py:66` — `handle_login` uses `data.get("email", "")` / `data.get("password", "")` directly, while `handle_register` (line 20) uses `RegisterRequest(**data)`. This is inconsistent. A malformed login request (e.g. missing `email` key) would silently pass with an empty string, then fail at the DB query with a misleading "Invalid credentials" error.

**Recommendation:** Use a Pydantic model for login input too (either reuse `LoginRequest` from the OpenAPI models or create a lightweight one).

### No token refresh flow on the client side after reconnect

When the WS reconnects (exponential backoff in `websocket.dart:209–222`), the client sends the stored access token via `sendAuth()`. But if that token has expired (1-hour lifetime per `auth.py:13`), the server will reject it (session lookup fails), and the client gets `{"type": "auth", "status": "error"}`. The client currently does **nothing** with this error — it just logs `Auth response: error` and does not resubscribe topics (`websocket.dart:147–151`). Worse, there is **no automatic refresh attempt** using the stored refresh token.

**This means:** After 1 hour, if the app loses and regains its WS connection, the user is silently logged out (no subscriptions work, no data loads) unless they manually trigger a re-login.

**Recommendation:** On `auth` error response, attempt a token refresh using the stored refresh token. If refresh succeeds, save new tokens and re-send `auth`. If refresh fails, clear tokens and redirect to login.

### Token sent in cleartext over WS

The auth message `{"type": "auth", "token": "<raw_access_token>"}` sends the raw token. This is acceptable if the WS is always over TLS (wss://), but there's no enforcement of this — the client will happily connect over `ws://` (`websocket.dart:57–58` derives scheme from `apiBaseUrl`, which defaults to `http://`).

**Minor concern.** In production this should be enforced, but for a dev/small project it's probably fine.

---

## 2. Sync Coverage (Subscriptions)

### What's subscribed vs what's not

The subscription system (`subscriptions.py:126–143`) covers:

| Topic | Covered |
|---|---|
| `items` (detail) | Yes |
| `items.edit` | Yes |
| `items.booked-dates` | Yes |
| `rent-requests` | Yes |
| `users.profile` | Yes |
| `users.items` | Yes |
| `users.ratings` | Yes |

The broadcast map (`subscriptions.py:145–184`) covers mutations on:

- items (create/update/delete, image upload/edit)
- rent-requests (message, offer, accept, confirm-borrow/return, mark-read)
- ratings (user/item submit)
- users (profile update, avatar upload/delete)

**Missing broadcasts:**

- **`users:follow` / `users:unfollow`** — These mutations are registered in the dispatcher but have **no entry in `ACTION_BROADCAST`**. If a user is viewing someone's profile and another user follows/unfollows them, the follower count won't update in real time. This may be intentional (follow counts aren't in the subscription topics), but it's inconsistent with the thoroughness of the rest.

- **`items:delete`** — The broadcast fires `("items", data["item_id"])`, but when an item is deleted, subscribers will get re-fetched data for a now-deleted item. The subscription should probably be closed/removed on the client side when a delete broadcast arrives.

- **`rent-requests:create`** — Not in `ACTION_BROADCAST`. When a new rent request is created, only the `items` topic broadcast would fire (from `items:featured` or `items:search`), but the owner's `myRentRequestsProvider` (which is a `FutureProvider`, not a `StreamProvider`) **won't auto-refresh**. The user must manually pull-to-refresh to see new incoming requests on their list.

### `FutureProvider` vs `StreamProvider` inconsistency

Some data is real-time (via `StreamProvider` + subscription):
- `itemDetailProvider` — `StreamProvider` ✅
- `rentRequestProvider` — `StreamProvider` ✅

Some data is one-shot (via `FutureProvider`):
- `myRentRequestsProvider` — `FutureProvider` (line 8) ❌ not live
- `featuredItemsProvider` — `FutureProvider` ❌ not live
- `searchItemsProvider` — `FutureProvider` ❌ not live
- `userProfileProvider` — `FutureProvider` ❌ not live
- `userItemsProvider` — `FutureProvider` ❌ not live
- `userRatingsProvider` — `FutureProvider` ❌ not live
- `bookedDatesProvider` — `FutureProvider` ❌ not live

This means, for example, if you're on the "My Requests" screen and someone sends you a message, the list won't update — you only get the real-time update when you tap into the individual `rentRequestProvider` (which *is* a StreamProvider). The **list** itself is stale until manual refresh.

This is a **design choice**, not necessarily a bug, but it's worth being aware of. The subscription topics exist for the detailed views but not for list views. Adding list subscriptions (e.g. `rent-requests:list`) would be more complex but would make the app feel truly real-time.

### Broadcast re-fetch creates N+1 queries

`main.py:153–174` — `_broadcast_after_dispatch` re-fetches full state from the DB for each affected topic subscriber. If an item update triggers broadcasts for `items`, `items.edit`, and `items.booked-dates`, that's 3 separate DB queries + dispatch calls per mutation. This is correct but could be slow under load. Acceptable for now.

---

## 3. REST Remnants

### Dead code: `server/src/handlers/` directory

The following files are **dead code** — not mounted in `main.py`, not imported by any WS code:

| File | Status |
|---|---|
| `server/src/handlers/__init__.py` | Empty, dead |
| `server/src/handlers/auth.py` | Full REST auth routes, dead (auth router not included) |
| `server/src/handlers/seeding.py` | Full REST seeding routes, dead (seeding router not included) |

These should be **deleted**.

### Active REST: `server/src/handlers/images.py`

This is **intentionally kept** — `main.py:62` mounts `images.router` for `GET /api/images/{image_id}`. Per `docs/WebSocket.md`, image serving stays as HTTP. This is correct.

### Dead dependencies in `server/src/dependencies.py`

`dependencies.py` defines 4 functions:

| Function | Used by |
|---|---|
| `get_current_user` | **Nobody** (was REST auth dependency) |
| `get_current_user_with_token` | **Nobody** (was REST auth dependency) |
| `get_optional_user` | **Nobody** (was REST dependency) |
| `require_user` | WS handlers (via import inside function bodies) |

The first three are dead code. Only `require_user` is alive. The dead functions also pull in FastAPI-specific imports (`Depends`, `HTTPBearer`, `HTTPException`) that are no longer needed by the WS path.

**Recommendation:** Remove the three dead functions and clean up the imports.

### Dead models in `server/src/models/openapi.py`

`LoginRequest` and `RefreshRequest` are defined in the generated OpenAPI models but are **never used** by any WS handler (WS handlers use raw `data.get()` calls). They exist because the OpenAPI spec still defines them (the spec is kept as the codegen source for both server Pydantic models and Dart client models).

This is fine — they're generated code, not manually maintained. But it's worth noting the OpenAPI spec is now only a **model source**, not a contract for server behavior.

### `pyproject.toml` stale mypy override

`pyproject.toml:48` still has `src.handlers.*` in the mypy `ignore_errors` overrides. Harmless but stale — should be updated to `src.ws.handlers.*` or removed if not needed.

### `retry_api_client.dart` fully removed ✅

No remaining imports. Clean removal.

---

## 4. Code Quality

### Two parallel notification systems

The codebase has **two different notification mechanisms** that serve overlapping purposes:

1. **`SubscriptionRegistry`** (`subscriptions.py`) — Sends structured `{"type": "update", "topic": ..., "data": ...}` messages to subscribed connections. This is the primary real-time sync mechanism.

2. **`NotificationRegistry`** (`notifications/registry.py`) — Sends arbitrary JSON strings to all connections of a given user. Used by `notify.py` to push rent-request participant notifications.

Both operate over the same WS connection but with **different message formats**. The `SubscriptionRegistry` sends structured updates routed by topic; the `NotificationRegistry` sends unstructured payloads routed by user ID. On the client side, `_onMessage` (`websocket.dart:139`) only routes messages with `type: "update"` (no `id`) to the subscription manager — messages from `NotificationRegistry` would fall through to the pending-request handler and be silently dropped (they have no `id` field, so `_pendingKeys.contains(id)` would be false, and they'd just be ignored).

**This means:** The `notify_rent_request_participant` function in `notify.py` is effectively a **no-op** on the client side — the notifications it sends are never handled. They arrive over the WS but are ignored by `_onMessage`.

If this notification system was intended to work with the WS rewrite, the client needs to handle these messages. If it's dead code, it should be removed.

### Mutable singleton: `AppConfig.wsApi`

`AppConfig.wsApi` (`app_config.dart:33`) is a **mutable static field** set by `WebSocketService` on construction. Every consumer accesses it via `AppConfig.wsApi!` with a null-assertion. This works because `WebSocketService` is created early (as a Riverpod `Provider`) and sets it immediately. But:

- There's a race condition: if any code calls `AppConfig.wsApi!` before `WebSocketService()` constructor runs, it crashes. Currently safe because `webSocketProvider` is watched in `MyApp.build()` which is the root widget.
- It's a global mutable singleton pattern — works but fragile. Riverpod could inject `WsApiClient` directly into providers that need it, eliminating the global.

### `currentChatRequestId` — hacky notification suppression

`websocket.dart:35` has a public mutable field `int? currentChatRequestId` set by `rent_request_chat_screen.dart:57,63,107`. It's used in `_onMessage` (line 166) to suppress notification sounds for the currently-open chat. This is a cross-cutting concern leaked into the WebSocket service layer.

**Recommendation:** Move notification suppression logic out of `WebSocketService`. The chat screen could handle this via the subscription stream instead (e.g. mark-as-read on open, or use a separate notification stream).

### Excessive debug logging

Throughout the client code, there are many `debugPrint` statements left from development:
- `auth.dart`: 10+ debug prints including token prefixes (`token.substring(0, 20)`)
- `token_storage.dart`: 10+ debug prints logging token presence
- `websocket.dart`: multiple `[ws]` debug prints

These are fine for debug builds but should be removed or gated behind a debug flag for production.

### Handler function signature inconsistency

WS handlers use `**kwargs` in some places but not others:
- `ws/handlers/seeding.py:18` — `async def handle_get_info(data, user, db, **kwargs)`
- `ws/handlers/seeding.py:35` — `async def handle_seed(data, user, db, **kwargs)`
- `ws/handlers/seeding.py:50` — `async def handle_decline_seed(data, user, db, **kwargs)`
- All other handlers: `async def handle_...(data, user, db)` (no `**kwargs`)

The `**kwargs` in seeding handlers is unused and unnecessary — the dispatcher only passes `(data, user, db)`.

### `_broadcast_after_dispatch` called outside the DB session context

In `main.py:276–294`, the broadcast is called **after** the `async with async_session_factory() as db:` block exits. This means the broadcast re-fetch creates its own DB sessions (line 167). This is correct behavior — the original mutation's DB session is closed before the broadcast happens, so fresh data is read. But it means the broadcast sees committed data, which is the right semantics.

### No handling of WS disconnect during broadcast

If a client disconnects between a mutation response and the broadcast (unlikely but possible), `sub_registry.broadcast` will catch the `Exception` on `ws.send_text` and log a warning. This is fine.

### `items.py:188` uses `data.pop("item_id")`

The update handler mutates the incoming `data` dict with `.pop()` before constructing `UpdateItemRequest(**data)`. This is fragile — if `UpdateItemRequest` ever needs `item_id` or if the data dict is used after this point, it'll be missing. Other handlers use `data["item_id"]` separately without popping.

---

## 5. Summary of Action Items

### High Priority

| # | Issue | Location |
|---|---|---|
| 1 | **No token refresh on WS reconnect** — users silently logged out after 1h | `websocket.dart:147–151`, server `main.py:208–247` |
| 2 | **`NotificationRegistry` notifications are dead on client** — messages arrive but are ignored | `notifications/registry.py`, `websocket.dart:139–196` |
| 3 | **Duplicated auth logic** — inline in `main.py` vs `ws/handlers/auth.py` | `main.py:208–247` |

### Medium Priority

| # | Issue | Location |
|---|---|---|
| 4 | Delete dead REST handler files (`handlers/auth.py`, `handlers/seeding.py`) | `server/src/handlers/` |
| 5 | Delete dead dependency functions (`get_current_user`, etc.) | `server/src/dependencies.py:17–80` |
| 6 | `handle_login` should validate input with Pydantic | `ws/handlers/auth.py:66` |
| 7 | `users:follow`/`users:unfollow` not in `ACTION_BROADCAST` | `subscriptions.py` |
| 8 | `rent-requests:create` not broadcast — list view stale | `subscriptions.py` |

### Low Priority

| # | Issue | Location |
|---|---|---|
| 9 | Remove `**kwargs` from seeding handlers | `ws/handlers/seeding.py` |
| 10 | Remove stale mypy override for `src.handlers.*` | `pyproject.toml` |
| 11 | Move `currentChatRequestId` out of `WebSocketService` | `websocket.dart:35` |
| 12 | Remove excess `debugPrint` statements | Client-wide |
| 13 | `items:update` handler pops `item_id` from data dict | `ws/handlers/items.py:188` |
| 14 | Enforce `wss://` in production or document TLS requirement | `websocket.dart:57–58` |
