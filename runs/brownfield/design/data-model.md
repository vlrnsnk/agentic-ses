# Data Model

## ShortLink (entity, in-memory store)
| Field | Type | Nullable | Notes |
|---|---|---|---|
| code | String | no | Primary key, unique short code |
| longUrl | String | no | Validated absolute URL |
| createdAt | Instant | no | Set from injected Clock at creation |
| expiresAt | Instant | yes | createdAt + expiresInMinutes; null means never expires |
| totalClicks | long | no | Incremented on successful redirect only |
| recentClicks | list | no | Existing click records, unchanged |

Expiry rule: a link is expired when `clock.instant()` is at or after `expiresAt`. Expired links remain in the repository.

Constructor compatibility: retain the existing ShortLink constructor (no expiry) and add an overload accepting `expiresAt`.

## RateLimit state (in-memory, service-scoped)
| Field | Type | Notes |
|---|---|---|
| key | String | Client IP from request.getRemoteAddr() |
| windowStart | Instant | Start of the current fixed window |
| count | int | Requests recorded in the current window |

Stored in a ConcurrentHashMap<String, Window>. Updates are atomic per key (compute). Stale windows (windowStart + windowLength <= now) are evicted opportunistically on access and by periodic sweep.

## RateLimitProperties (configuration)
- `app.ratelimit.max-requests` (int, default 10)
- `app.ratelimit.window-seconds` (long, default 60)

## Errors
- LinkExpiredException -> HTTP 410, body `ErrorResponse`.
- RateLimitExceededException (carries retryAfterSeconds) -> HTTP 429 with `Retry-After` header, body `ErrorResponse`.
- Invalid expiresInMinutes -> HTTP 400, body `ErrorResponse`.