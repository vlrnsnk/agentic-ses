# Data Model

## Entity: Link
| Field | Type | Constraints |
|---|---|---|
| shortCode | String(7) | Primary key, unique, `[A-Za-z0-9]{7}`, system-generated |
| longUrl | String | Max 2048 chars, absolute http/https URI |
| createdAt | Instant | Set on creation, UTC |
| totalClicks | long | Non-negative, incremented per redirect |

Relationships: Link 1 — * Click (owned by link; click history is stored per link).

## Entity: Click
| Field | Type | Constraints |
|---|---|---|
| shortCode | String(7) | Foreign key to Link.shortCode |
| timestamp | Instant | Set when the redirect is processed, UTC |
| userAgent | String | Nullable, truncated to max 512 chars |

Retention: in-memory only, bounded per link to the most recent N clicks for analytics purposes (N = 10 returned); total count kept as a separate counter so it is not limited by the history bound.

## Repository Interfaces (storage-agnostic)
- `LinkRepository`: `save(Link)`, `findByShortCode(String)`, `existsByShortCode(String)`.
- `ClickRepository`: `record(String shortCode, Click click)` atomically increments total and appends to history; `findRecent(String shortCode, int limit)`, `countByShortCode(String)`.

Implementations: `InMemoryLinkRepository` and `InMemoryClickRepository` using `ConcurrentHashMap` and per-link synchronized or atomic structures (bounded deque). Services depend only on interfaces.

## Future Considerations
- Optional `expiresAt` and `disabled` fields on Link for the brownfield expiry feature; keep Link as a mutable-by-service aggregate to ease schema evolution.
