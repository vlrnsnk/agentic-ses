# Data Model

## Entities

### ShortLink (aggregate root)
| Field | Type | Constraints |
|---|---|---|
| code | String | Exactly 7 chars, [A-Za-z0-9], unique, system-generated, immutable |
| longUrl | String | Absolute http/https URL, max 2048 chars, immutable |
| createdAt | Instant | Set at creation, immutable |
| totalClicks | long | Non-negative, atomically incremented on every redirect |
| recentClicks | bounded deque of ClickEvent | Max 10 entries, newest retained, oldest evicted |

### ClickEvent (value object)
| Field | Type | Constraints |
|---|---|---|
| timestamp | Instant | Time of redirect |
| userAgent | String | Nullable, raw `User-Agent` header, no IP address stored anywhere |

## Relationships
- ShortLink 1 -- 0..* ClickEvent, but only the last 10 ClickEvents are retained; `totalClicks` tracks the full count independently.

## Repository Interface (storage-agnostic)
`ShortLinkRepository`
- `boolean existsByCode(String code)`
- `ShortLink save(ShortLink link)` — inserts only if code absent; returns false/throws on collision
- `Optional<ShortLink> findByCode(String code)`
- `void recordClick(String code, ClickEvent event)` — atomically increments count and appends to bounded list

Implementation `InMemoryShortLinkRepository` uses `ConcurrentHashMap<String, ShortLink>`; each ShortLink uses an `AtomicLong` for totalClicks and a synchronized bounded `ArrayDeque` (capacity 10) for recent clicks.

## Invariants
- Codes are unique across the store.
- `recentClicks.size() <= 10`.
- `totalClicks >= recentClicks.size()`.
- No field holds an IP address.

## Code Generation
- 7 chars drawn from a 62-character alphabet using `SecureRandom`.
- Up to N (e.g., 5) retries on collision before failing with an internal error.
