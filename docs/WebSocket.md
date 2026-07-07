# WebSocket API

Shareloop uses a single authenticated WebSocket connection per app session for all data operations. The WebSocket replaces REST for all read/write data access, except image serving (which stays HTTP).

## Connection

```
ws://<host>/ws
wss://<host>/ws
```

When behind the nginx proxy (production), use:

```
ws://<host>/ws
```

## Authentication

The WebSocket does NOT use a token in the URL. Instead:

1. Open a raw WebSocket connection to `/ws`.
2. Send a JSON auth message as your **first frame**:

```json
{"type": "auth", "token": "<access_token>"}
```

- The server expects this message within **5 seconds** of connecting.
- If no valid auth message is received in time, the server closes the connection.
- On success, the server responds with:

```json
{"type": "auth", "status": "ok"}
```

- On failure, the server responds with an error and closes:

```json
{"type": "auth", "status": "error"}
```

## Request/Response Protocol

After authentication, the client sends JSON request messages and the server responds with JSON response messages. Every request should include an `id` field for correlation.

### Request Format

```json
{
  "id": "req-001",
  "type": "<action_type>",
  "data": { ... }
}
```

### Success Response

```json
{
  "id": "req-001",
  "type": "<action_type>",
  "status": "ok",
  "data": { ... }
}
```

### Error Response

```json
{
  "id": "req-001",
  "type": "<action_type>",
  "status": "error",
  "error": { "code": 404, "message": "Not found" }
}
```

## Action Types

### Items

| Action | Auth | `data` fields | Response |
|---|---|---|---|
| `items:featured` | Optional | `{ "lat"?, "lng"? }` | `ItemOverview[]` |
| `items:search` | No | `ItemSearchRequest` fields | `ItemOverview[]` |
| `items:create` | Required | `CreateItemRequest` fields | `CreateItemResponse` |
| `items:get` | No | `{ "item_id": int }` | `ItemDetail` |
| `items:update` | Required | `{ "item_id": int, ...UpdateItemRequest }` | `CreateItemResponse` |
| `items:delete` | Required | `{ "item_id": int }` | `null` |
| `items:booked-dates` | No | `{ "item_id": int }` | `{ startDate, endDate }[]` |
| `items:get-edit` | Required | `{ "item_id": int }` | `ItemEditDetail` |
| `items:images:upload` | Required | `{ "item_id": int, ...UploadItemImageRequest }` | `UploadItemImageResponse` |
| `items:images:edit` | Required | `{ "item_id": int, ...EditItemImagesRequest }` | `null` |

### Rent Requests

| Action | Auth | `data` fields | Response |
|---|---|---|---|
| `rent-requests:create` | Required | `{ "item_id": int }` | `RentRequestDetail` |
| `rent-requests:list` | Required | `{}` | `RentRequestOverview[]` |
| `rent-requests:get` | Required | `{ "request_id": int }` | `RentRequestDetail` |
| `rent-requests:mark-read` | Required | `{ "request_id": int }` | `null` |
| `rent-requests:messages:send` | Required | `{ "request_id": int, "content": str }` | `Message` |
| `rent-requests:offers:create` | Required | `{ "request_id": int, ...CreateOfferRequest }` | `RentOffer` |
| `offers:accept` | Required | `{ "offer_id": int }` | `RentOffer` |
| `rent-requests:confirm-borrow` | Required | `{ "request_id": int }` | `RentRequestDetail` |
| `rent-requests:confirm-return` | Required | `{ "request_id": int }` | `RentRequestDetail` |

### Ratings

| Action | Auth | `data` fields | Response |
|---|---|---|---|
| `ratings:user:submit` | Required | `{ "request_id": int, ...SubmitUserRatingRequest }` | `UserRating` |
| `ratings:item:submit` | Required | `{ "request_id": int, ...SubmitItemRatingRequest }` | `ItemRating` |

### Users

| Action | Auth | `data` fields | Response |
|---|---|---|---|
| `users:profile:get` | Optional | `{ "user_id": int }` | `UserProfile` |
| `users:profile:update` | Required | `{ "user_id": int, ...UpdateUserProfileRequest }` | `UserProfile` |
| `users:items` | No | `{ "user_id": int }` | `ItemOverview[]` |
| `users:ratings` | No | `{ "user_id": int }` | `UserRatingDetail[]` |
| `users:follow` | Required | `{ "user_id": int }` | `null` |
| `users:unfollow` | Required | `{ "user_id": int }` | `null` |
| `users:avatar:upload` | Required | `{ "user_id": int, ...UploadItemImageRequest }` | `UploadItemImageResponse` |
| `users:avatar:delete` | Required | `{ "user_id": int }` | `null` |

All `data` payloads match the corresponding OpenAPI schema definitions in `api/shareloop.openapi.yaml`.

## Push Events

After authentication, the server may push JSON text frames for real-time updates. These are **not** responses to requests and have no `id` or `status` fields:

```json
{
  "type": "<event_type>",
  "rent_request_id": <int>,
  "data": { ... }
}
```

### Event Types

| Type | Fires when | `data` shape |
|---|---|---|
| `message.created` | A participant sends a chat message | `Message` object |
| `offer.created` | A participant creates or counters an offer | `RentOffer` object |
| `offer.accepted` | The owner accepts an offer | `RentOffer` object |
| `borrow.confirmed` | The owner confirms the item was borrowed | `RentRequest` object |
| `return.confirmed` | The owner confirms the item was returned | `RentRequest` object |

All `data` payloads match the corresponding OpenAPI schema definitions.

## Client Behaviour

- One connection per authenticated app session.
- If the connection drops, reconnect and re-authenticate.
- On receiving a push event, the client can refetch the affected rent request via `rent-requests:get`.
- There is no server-side heartbeat; clients should not rely on ping/pong (the connection stays open indefinitely).
