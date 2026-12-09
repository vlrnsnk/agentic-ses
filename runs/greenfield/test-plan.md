# Test Plan: URL Shortener Prototype API

## 1. Test Strategy Overview

### 1.1 Test Levels
- **Unit tests**: Isolated tests for `ShortCodeGenerator`, URL validation utility, `InMemoryShortLinkRepository`, and `LinkService` (tasks 14-17). Dependencies mocked where appropriate.
- **Integration / web-layer tests**: Spring `MockMvc` tests exercising controllers, DTO serialization, validation, and the global exception handler against the full Spring context (task 18).
- **Concurrency tests**: Multi-threaded tests validating thread safety of the repository and click recording (tasks 16, 19).
- **Contract tests**: Responses are verified against the OpenAPI 3.1 spec (`design/openapi.yaml`): status codes, required fields, field formats (`date-time`, `uri`), `pattern` constraints on codes, `maxItems: 10` on `recentClicks`, and `ErrorResponse` shape on all 4xx responses.

### 1.2 Tooling
- JUnit 5, Spring Boot Test, MockMvc, AssertJ, optionally a JSON schema validator for contract checks against the OpenAPI document.

### 1.3 Scope Exclusions
- No persistence, authentication, rate limiting, or retention policy (prototype limitations, documented in README).
- No load/performance testing beyond the concurrency correctness test.

## 2. API Endpoint Test Cases

### 2.1 POST /api/links (operationId: createLink)

| ID | Scenario | Input | Expected |
|----|----------|-------|----------|
| POST-01 | Create valid https link | `{"longUrl":"https://example.com/a"}` | 201, body has `code` (7 chars `[A-Za-z0-9]`), `shortUrl`, `longUrl` equal to input, `createdAt` valid ISO date-time |
| POST-02 | Create valid http link | `{"longUrl":"http://example.com"}` | 201 |
| POST-03 | Two identical long URLs | same URL twice | 201 both, distinct codes |
| POST-04 | Missing `longUrl` | `{}` | 400, ErrorResponse with status 400 |
| POST-05 | Unknown extra property | `{"longUrl":"https://a.com","foo":1}` | 400 (additionalProperties false) |
| POST-06 | Non-http scheme | `ftp://example.com` | 400 |
| POST-07 | `javascript:` scheme | `javascript:alert(1)` | 400 |
| POST-08 | Relative URL | `/path/only` | 400 |
| POST-09 | Malformed URL | `http://` / `not a url` | 400 |
| POST-10 | Empty string | `""` | 400 |
| POST-11 | Exactly 2048 chars | valid https URL length 2048 | 201 |
| POST-12 | 2049 chars | valid https URL length 2049 | 400 |
| POST-13 | Non-string `longUrl` (number, null, object) | `{"longUrl":123}` | 400 |
| POST-14 | Malformed JSON body | `{"longUrl":` | 400 with ErrorResponse |
| POST-15 | Missing Content-Type | valid body without JSON content type | 4xx (415 or 400), not 201 |
| POST-16 | URL with query/fragment and unicode path | `https://example.com/p?q=1#f` | 201, longUrl preserved |

### 2.2 GET /api/links/{code}/analytics (operationId: getLinkAnalytics)

| ID | Scenario | Expected |
|----|----------|----------|
| ANA-01 | Newly created link, no clicks | 200, `totalClicks=0`, `recentClicks=[]` |
| ANA-02 | After 1 redirect | `totalClicks=1`, one entry in `recentClicks` with `timestamp` |
| ANA-03 | After 12 redirects | `totalClicks=12`, `recentClicks.length=10` |
| ANA-04 | Ordering | `recentClicks` sorted most recent first |
| ANA-05 | `userAgent` present in request | `recentClicks[0].userAgent` equals sent value |
| ANA-06 | `userAgent` absent | `userAgent` null or omitted (nullable) |
| ANA-07 | Response contains code and longUrl matching the created link | matches POST response |
| ANA-08 | Code of 6 chars | 400 |
| ANA-09 | Code of 8 chars | 400 |
| ANA-10 | Code with invalid chars (`abc-123`, `abc_123`, spaces) | 400 |
| ANA-11 | Valid format but unknown code | 404 with ErrorResponse |
| ANA-12 | Analytics does not record a click itself | totalClicks unchanged after GET analytics |

### 2.3 GET /{code} (operationId: redirectLink)

| ID | Scenario | Expected |
|----|----------|----------|
| RED-01 | Valid code | 302, `Location` header equals original longUrl |
| RED-02 | Each redirect increments totalClicks by exactly 1 | verified via analytics |
| RED-03 | Redirect records a click event with timestamp | `recentClicks` contains new event |
| RED-04 | Redirect with User-Agent header | userAgent stored on click event |
| RED-05 | Unknown valid-format code | 404 ErrorResponse; no click recorded |
| RED-06 | Malformed code (length 6, 8, invalid chars) | 400 ErrorResponse |
| RED-07 | Code `api` path collision (e.g. `GET /api`) | not treated as short code; not 302 |
| RED-08 | Location header is absolute and matches longUrl exactly | string equality |

### 2.4 Error Response Contract
- All 400/404 responses return `application/json` body with integer `status`, string `error`, string `message`.
- `status` in body equals HTTP status code.

## 3. Design Task Test Cases

### task-1 Maven project / Spring Boot setup
- Application context loads (`@SpringBootTest` smoke test).
- Java 17 target verified in build.

### task-2 Domain model (ShortLink, ClickEvent)
- Construction and getters; ClickEvent timestamp and nullable userAgent.

### task-3 ShortLinkRepository interface
- Compile-level verification; implementation contract covered in task-4 tests.

### task-4 InMemoryShortLinkRepository
- Save and find by code; find unknown returns empty.
- Total count accurate after N clicks.
- Last-10 window retains only 10 most recent, most recent first.
- Window does not grow beyond 10 regardless of click volume.

### task-5 ShortCodeGenerator (SecureRandom)
- Output length exactly 7.
- Characters only `[A-Za-z0-9]`.
- Generate 100,000 codes: no duplicates expected statistically (assert uniqueness in batch of 10,000).
- Collision retry: stub repository to report collision on first N attempts; generator returns a code not in use and stops after success.
- Bounded retry: if all attempts collide, failure is surfaced (not infinite loop).
- Uses `SecureRandom` (verify via injection or code inspection).

### task-6 URL validation utility
- Accepts `http://` and `https://` absolute URLs with host.
- Rejects `ftp`, `file`, `javascript`, `data`, relative URLs, null, empty, whitespace-only, malformed strings.
- Rejects length > 2048.
- Accepts exactly 2048 chars.

### task-7 LinkService
- `create` returns link with generated code and stores it.
- `create` with invalid URL throws validation exception (no storage).
- `resolve` with valid code returns longUrl and records click.
- `resolve` unknown code throws not-found exception; no click recorded.
- `getAnalytics` returns totalClicks and up to 10 recentClicks.
- `getAnalytics` unknown code throws not-found.

### task-8 DTOs
- Serialization produces field names matching OpenAPI (`longUrl`, `shortUrl`, `createdAt`, `totalClicks`, `recentClicks`, `userAgent`).
- `CreateLinkRequest` rejects unknown fields on deserialization.

### task-9 LinkController
- POST and GET analytics wired to correct operations and status codes (covered by POST-* and ANA-* MockMvc tests).

### task-10 RedirectController
- GET /{code} returns 302 and Location (RED-* tests).

### task-11 Global exception handler
- Validation errors -> 400 ErrorResponse.
- Not-found -> 404 ErrorResponse.
- Unexpected exceptions do not leak stack traces in body.

### task-12 Path variable validation
- Length and charset enforced on `{code}` for both endpoints (ANA-08..10, RED-06).

### task-13 Configuration / no IP logging
- Assert no request IP is stored in `ClickEvent` (fields only timestamp, userAgent).
- Log output captured during redirect test contains no client IP (e.g., MockMvc with `remoteAddr` set to a known value; assert absence in captured logs).
- Application properties load without error.

### task-20 README
- Document review: API usage examples, prototype limitations (in-memory, no auth, no retention policy), OpenAPI location.

## 4. Concurrency Test Cases

- **CONC-01**: Create one link; fire 50 threads x 200 redirects in parallel (10,000 total). After completion, `totalClicks` must equal exactly 10,000. Use a `CountDownLatch` to start all threads simultaneously.
- **CONC-02**: Concurrent redirects and analytics reads: no exceptions, `recentClicks.length <= 10` always, `totalClicks` monotonically non-decreasing across reads.
- **CONC-03**: Concurrent creates produce unique codes (no duplicate codes stored; repository size equals number of successful creates).
- **CONC-04**: Concurrent create and redirect on different links do not interfere.

## 5. Edge Cases and Error Scenarios

- Code exactly at pattern boundary: `AAAAAAA`, `zzzzzzz`, `0000000` (valid format; unknown -> 404 unless created).
- URL with trailing slash vs without: treated as distinct longUrls.
- Very large click count (e.g., > 2^31) reflected in `totalClicks` as int64 (unit-level with repository counter seeded or looped).
- Non-UTF-8 / percent-encoded characters in longUrl: accepted if valid absolute http(s) URI.
- HTTP method mismatch (e.g., PUT /api/links) -> 405.
- Unknown route (e.g., `/api/unknown`) -> 404 or handled consistently; ensure not mistaken for short code redirect (note `/api/...` multi-segment paths do not match `/{code}`).
- Redirect to a code with whitespace or URL-encoded characters -> 400.

## 6. Test Data Requirements

- Valid URLs: `https://example.com`, `http://example.org/path?x=1#frag`, a 2048-char https URL, a 2049-char https URL.
- Invalid URLs: `ftp://a.com`, `javascript:alert(1)`, `/relative`, `http://`, `not a url`, `""`, `data:text/plain,hi`, `file:///etc/passwd`.
- Codes: valid 7-char alphanumeric generated at runtime; malformed: `abc`, `abcdefgh`, `abc-123`, `abc 123`, `abc_123`.
- User-Agent strings: `Mozilla/5.0 (test)`, absent header, empty string.
- Concurrency: 50 threads, 200 iterations each.
- Collision simulation: stub repository returning "exists" for first 1-3 generated codes.

## 7. Acceptance Criteria

1. All endpoints in `openapi.yaml` (POST /api/links, GET /api/links/{code}/analytics, GET /{code}) are implemented and return the documented status codes and response shapes.
2. Every short code generated is exactly 7 characters from `[A-Za-z0-9]`, produced via `SecureRandom`, with collision retry.
3. Only `http` and `https` absolute URLs up to 2048 characters are accepted; all others return 400 with `ErrorResponse`.
4. Each successful redirect returns 302 with the exact original URL in `Location` and increments `totalClicks` by exactly one.
5. `recentClicks` never exceeds 10 entries, is ordered most recent first, and `totalClicks` is exact under concurrency (CONC-01 passes deterministically).
6. Unknown valid-format codes return 404; malformed codes return 400; both with `ErrorResponse` body.
7. No client IP address is logged or persisted in click events.
8. All unit, web-layer, and concurrency tests pass in CI.
9. README documents API usage, prototype limitations (in-memory storage, no authentication, no retention policy), and the OpenAPI spec location.
