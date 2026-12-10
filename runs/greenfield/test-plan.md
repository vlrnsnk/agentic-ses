# Test Plan: URL Shortener API

## 1. Test Strategy Overview

### 1.1 Test Levels
- **Unit tests**: Code generator (7 chars, 62-char alphabet, collision retry), URL validation (absolute http/https only), LinkStats recording (bounded 10-click window, atomic total count, thread safety), and service-level logic for LinkService, RedirectService, AnalyticsService (with repositories mocked or in-memory).
- **Integration tests**: Spring Boot test context (MockMvc or TestRestTemplate) exercising the full HTTP stack for every endpoint, including global exception handling and header behavior.
- **Contract tests**: Responses validated against `design/openapi.yaml` (status codes, required fields, schema shapes, `maxItems: 10`, `pattern` constraints, `Location` header on 302).

### 1.2 Scope
- In scope: POST /api/links, GET /{code}, GET /api/links/{code}/analytics, error handling (400, 404, 500), public access, User-Agent capture, absence of IP storage.
- Out of scope: persistence across restarts (in-memory by design), authentication (none), rate limiting, custom aliases, deduplication (explicitly not supported).

### 1.3 Tooling
- JUnit 5, Spring Boot Test, MockMvc, AssertJ, Mockito; concurrency tests via ExecutorService/CountDownLatch.

---

## 2. Test Cases per API Endpoint

### 2.1 POST /api/links (operationId: createLink)

**Positive**
- TC-C-01: Valid `https://example.com/path` returns 201 with body `ShortLink` containing `code` (7 chars matching `^[A-Za-z0-9]{7}$`), `longUrl` equal to input, `shortUrl` absolute URI containing `code`, and `createdAt` as ISO date-time.
- TC-C-02: Valid `http://example.com` returns 201.
- TC-C-03: Two identical long URLs produce two different codes (no deduplication).
- TC-C-04: Long URL with query string and fragment is preserved exactly.
- TC-C-05: Response `Content-Type` is `application/json`.

**Negative / Validation (400)**
- TC-C-06: Missing `longUrl` returns 400 with `ErrorResponse` (status=400, non-empty message).
- TC-C-07: `longUrl` null returns 400.
- TC-C-08: `longUrl` empty string returns 400.
- TC-C-09: `longUrl` without scheme (`example.com`) returns 400.
- TC-C-10: Non-http(s) schemes (`ftp://x.com`, `javascript:alert(1)`, `file:///etc/passwd`, `mailto:a@b.com`) return 400.
- TC-C-11: Relative URL (`/path`) returns 400.
- TC-C-12: `https://` with no host (`https://`) returns 400 (fails `^https?://.+`).
- TC-C-13: Malformed URL with spaces or invalid characters returns 400.
- TC-C-14: Additional unknown property in body (`additionalProperties: false`) returns 400.
- TC-C-15: Malformed JSON body returns 400 with `ErrorResponse`.
- TC-C-16: Non-string `longUrl` (number, boolean, object) returns 400.
- TC-C-17: Missing or wrong Content-Type returns 400 or 415 (verify chosen behavior is documented and consistent with ErrorResponse).

**Boundary**
- TC-C-18: Very long URL (e.g., 2048+ chars) — verify behavior is defined (accepted or 400) and documented.
- TC-C-19: URL with unicode/IDN host — verify accepted or rejected consistently.

### 2.2 GET /{code} (operationId: redirectLink)

**Positive**
- TC-R-01: Existing code returns 302 with `Location` header equal to original `longUrl`.
- TC-R-02: Redirect records exactly one click before response is returned (synchronous): immediately after 302, analytics total increases by 1.
- TC-R-03: User-Agent header is captured on click; when absent, click stores null `userAgent`.
- TC-R-04: Multiple redirects increment total clicks accordingly.

**Negative**
- TC-R-05: Unknown 7-char code returns 404 with `ErrorResponse`.
- TC-R-06: Code of wrong length (6 or 8 chars) returns 400 or 404 per design; verify consistent with pattern constraint and documented.
- TC-R-07: Code containing invalid characters (`abc-123`, `ab cd12`) returns 400 or 404; must not 500.
- TC-R-08: Case sensitivity: a code differing only in letter case from an existing code returns 404 (unless the code truly matches).
- TC-R-09: Click is NOT recorded for unknown codes (total clicks for no link is unaffected).

### 2.3 GET /api/links/{code}/analytics (operationId: getLinkAnalytics)

**Positive**
- TC-A-01: Newly created link returns 200 with `code`, `totalClicks=0`, `recentClicks=[]`.
- TC-A-02: After N clicks (N<10), `totalClicks=N`, `recentClicks` length N, most recent first (verify ordering by timestamp).
- TC-A-03: After exactly 10 clicks, `recentClicks` length is 10.
- TC-A-04: After 15 clicks, `totalClicks=15`, `recentClicks` length capped at 10, containing the 10 most recent, ordered most recent first.
- TC-A-05: 1000+ clicks: `totalClicks` equals 1000 exactly; window still 10.
- TC-A-06: Each `Click` item has only `timestamp` and `userAgent`; no IP or other PII fields present in response.
- TC-A-07: `userAgent` null when request had no User-Agent header.

**Negative**
- TC-A-08: Unknown code returns 404 with `ErrorResponse`.
- TC-A-09: Invalid code format returns 400 or 404 (not 500).

---

## 3. Test Cases per Design Task

- **task-1 (Maven/Spring Boot setup)**: Build succeeds with `mvn test`; application context loads; Java 17 target verified.
- **task-2 (Domain model ShortLink, Click, LinkStats)**: Unit tests verifying field population and immutability of value fields where applicable.
- **task-3 (Repository interfaces)**: Contract tests that both interfaces expose the operations used by services (save, findByCode, record/lookup stats).
- **task-4 (In-memory ConcurrentHashMap repos)**: Save/find round-trip; find of missing key returns empty; no cross-link leakage.
- **task-5 (Thread-safe LinkStats, atomic total, 10-click window)** — see Section 4.2.
- **task-6 (Code generator)** — see Section 4.1.
- **task-7 (URL validation)** — see Section 4.1.
- **task-8 (LinkService create)**: Returns ShortLink with generated code; propagates validation failure; collision retry exercised with a stubbed generator returning duplicates first.
- **task-9 (RedirectService)**: Resolves code, records click before returning URL; unknown code throws not-found; click recorded only on success.
- **task-10 (AnalyticsService)**: Returns total and last 10 most-recent-first; unknown code throws not-found.
- **task-11 (POST controller)**: 201 and 400 mapping (covered by TC-C-*).
- **task-12 (GET /{code} controller)**: 302 with Location; 404 path (TC-R-*).
- **task-13 (Analytics controller)**: 200 and 404 (TC-A-*).
- **task-14 (Global exception handling)**: Each of 400, 404, 500 produces `ErrorResponse` JSON with `status` and `message`; 500 test forces an unexpected exception from a stub and asserts no stack trace leaks into body.
- **task-15 (Public access, User-Agent only)**: Requests without any Authorization header succeed on all endpoints; stored Click contains no IP field; request IP not persisted (verify via reflection/schema of Click and absence in analytics output).
- **task-16 (Unit tests for generator, validation, LinkStats)**: Delivered per Section 4.
- **task-17 (Service unit tests)**: Delivered per Section 3 entries for task-8/9/10.
- **task-18 (Integration tests)**: Covers TC-C-*, TC-R-*, TC-A-* end to end.
- **task-19 (README)**: Review checklist — documents API usage, in-memory limitations (data lost on restart, unbounded memory growth), known risks (no auth, no rate limiting, possible abuse, code-space collision risk).

---

## 4. Unit Test Detail

### 4.1 Code Generator and URL Validation
- Generated codes are exactly 7 characters, all in `[A-Za-z0-9]`.
- Over a large sample (e.g., 100k), all 62 characters appear; distribution roughly uniform (chi-square tolerance).
- Generator uses `SecureRandom` (verify via injection or code inspection test).
- Collision retry: stub repository reporting collision on first K attempts; generator succeeds on next attempt; after max retries, failure is surfaced as a 500-class error (define and assert).
- URL validation accepts `http://a.b`, `https://a.b/x?y#z`; rejects `ftp://`, `//host`, `http://` , empty, null, whitespace-only, strings with leading/trailing whitespace (decide and assert).

### 4.2 LinkStats Window and Concurrency
- Recording 0 clicks: total 0, window empty.
- Recording 1..10 clicks: window holds all, order most-recent-first.
- Recording 11+ clicks: window holds exactly 10 most recent; oldest evicted.
- Total count equals number of recorded clicks regardless of window size.
- Concurrency: 32 threads × 1,000 clicks each on one LinkStats → total exactly 32,000; no exception; window size exactly 10 and contains only valid Click objects.
- Concurrent reads during writes never return a window larger than 10 or null entries.

---

## 5. Edge Cases and Error Scenarios

- Malformed JSON, empty body, body is array instead of object.
- Huge request body (e.g., several MB) — expect 400 or 413; must not crash with 500.
- Code path variables with URL-encoded characters (`%2F`, `%00`).
- Concurrent creation of many links: all codes unique (no duplicate keys in map).
- Clock-related: `createdAt` and click `timestamp` are valid ISO-8601 in UTC.
- Repository throws unexpected RuntimeException → 500 `ErrorResponse`, no stack trace in body.
- HEAD/OPTIONS requests on endpoints: verify behavior is defined (not 500).
- Redirect following: client following 302 reaches target (integration sanity only; target need not exist).

---

## 6. Test Data Requirements

| Data Set | Purpose |
|---|---|
| Valid URLs: `https://example.com`, `http://example.org/a/b?x=1#f` | Positive create/redirect |
| Invalid URLs: `example.com`, `ftp://x`, `javascript:alert(1)`, `/rel`, `https://`, `` (empty), `null` | Validation negatives |
| Valid codes from prior creation (captured in test setup) | Redirect/analytics positives |
| Malformed codes: `abc`, `abcdefgh`, `abc-123`, `ABCDEFG` (non-existent) | Pattern/404 handling |
| User-Agent values: `curl/8.0`, `Mozilla/5.0 ...`, absent header, empty string | userAgent capture |
| Click volumes: 0, 1, 9, 10, 11, 15, 1000 | Window and total semantics |
| Thread pool: 32 threads × 1000 ops | Concurrency |

Test data is generated per test (no shared mutable state) because the store is in-memory and tests must be isolated; `@BeforeEach` resets the repositories.

---

## 7. Acceptance Criteria

1. All endpoints in `design/openapi.yaml` return the documented status codes and response schemas for the cases listed in Section 2.
2. POST /api/links returns 201 for every valid absolute http/https URL and 400 for every invalid one listed in TC-C-06..TC-C-17.
3. GET /{code} returns 302 with a correct `Location` header and records exactly one click synchronously before the response; returns 404 for unknown codes.
4. Analytics returns `totalClicks` equal to the exact number of successful redirects, and `recentClicks` with at most 10 items, most recent first.
5. No response or stored object contains an IP address; only `timestamp` and `userAgent` are present in click data.
6. All endpoints are reachable without authentication.
7. Error responses across 400, 404, and 500 are `ErrorResponse` JSON with `status` and `message`, and never leak stack traces.
8. Generated codes are 7 chars from the 62-char alphabet, generated via a secure random source, with collisions retried and no duplicate codes stored.
9. Concurrency test: 32,000 concurrent clicks yield `totalClicks` = 32,000 and a window of exactly 10 without exceptions.
10. `mvn test` passes with unit and integration suites green, and the README (task-19) documents API usage, in-memory limitations, and known risks.
