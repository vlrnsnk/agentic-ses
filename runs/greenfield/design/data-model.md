# Data Model

## Entities

### ShortLink
- `code` (String, 7 chars, [A-Za-z0-9], case-sensitive, unique, primary key)
- `longUrl` (String, absolute http/https URL, max 2048 chars)
- `createdAt` (Instant, UTC)
- `totalClicks` (long, non-negative, monotonically increasing, updated atomically)
- `recentClicks` (bounded deque of ClickEvent, capacity 10, newest retained)

### ClickEvent
- `timestamp` (Instant, UTC)
- `userAgent` (String, nullable, as sent by client)

No IP addresses or other identifiers are stored.

## Relationships
- ShortLink 1 -- 0..* ClickEvent (only the last 10 retained; total count kept separately)

## Repository Interface
- `ShortLinkRepository`
  - `save(ShortLink)` / `findByCode(String) : Optional<ShortLink>`
  - `existsByCode(String) : boolean` (used for collision retry)
  - `recordClick(String code, ClickEvent event) : Optional<ShortLink>` (atomic increment and window update)
- In-memory implementation uses `ConcurrentHashMap<String, ShortLink>`; per-link click updates are synchronized on the entity or use a lock-free structure guarding the deque.

## Invariants
- `totalClicks` >= size of `recentClicks`
- `recentClicks.size()` <= 10
- Codes are never reused within process lifetime.
- Code generation uses SecureRandom; collisions are retried until unique.

## Notes for Future Database
- Do not rely on object identity or map ordering; `recentClicks` ordering must be expressed by timestamp/sequence column.
- Click writes may be moved to an async or batched path later.
