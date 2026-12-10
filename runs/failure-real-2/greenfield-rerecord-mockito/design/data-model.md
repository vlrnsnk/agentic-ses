# Data Model

## Entity: ShortLink
- `code` (String, 7 chars, [A-Za-z0-9], primary key, system-generated with secure randomness, unique)
- `longUrl` (String, absolute http/https URL, required)
- `createdAt` (Instant, required)
- Relationships: one ShortLink has one LinkStats (1:1).

## Entity: LinkStats
- `code` (String, foreign key to ShortLink.code, primary key)
- `totalClicks` (long, >= 0, incremented atomically for every click, never trimmed)
- `recentClicks` (bounded deque/ring buffer of Click, max size 10, most recent retained)
- Concurrency: updates must be thread-safe (e.g., AtomicLong for totalClicks; synchronized or lock-guarded ring buffer for recentClicks, or a single per-link lock).

## Value Object: Click
- `timestamp` (Instant, required)
- `userAgent` (String, nullable; raw User-Agent header, may be absent)
- IP addresses are never stored.

## Storage (prototype)
- In-memory `ConcurrentHashMap<String, ShortLink>` and `ConcurrentHashMap<String, LinkStats>` behind repository interfaces:
 - `LinkRepository`: save(ShortLink), findByCode(String), existsByCode(String)
 - `LinkStatsRepository`: findByCode(String), recordClick(String code, Click click) (atomic total increment and bounded window append), create(String code)
- Repository interfaces are the only storage contract used by services; a future database implementation replaces the implementations only.

## Code Generation
- 7 characters drawn from 62-char alphabet using SecureRandom.
- On collision (existsByCode true), regenerate; bounded retry with failure raised if exhausted.

## Retention
- No link expiration or eviction in this version; memory growth is unbounded (documented risk).
