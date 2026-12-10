# Test Plan: URL Shortener Prototype

## 1. Test Strategy Overview

### 1.1 Unit Tests
- Scope: `ShortCodeGenerator`, URL validation, `LinkService` collision retry logic, `InMemoryShortLinkRepository` (including concurrent click recording and bounded 10-entry click deque), DTO mapping.
- Tooling: JUnit 5, AssertJ, Mockito where collaborators are needed.
- Goal: fast, deterministic, no Spring context.

### 1.2 Integration Tests
- Scope: HTTP layer end-to-end through Spring MVC for `POST /api/links`, `GET /api/links/{code}/stats`, and `GET /{code}`, including validation, exception handler, and logging exclusion of remote address.
- Tooling: `@WebMvcTest` or `@SpringBootTest` with MockMvc / WebTestClient.
- Goal: verify wiring, status codes, headers, JSON shape, and ErrorResponse format.

### 1.3 Contract Tests
- Scope: verify runtime responses conform to `design/openapi.yaml` (status codes, required fields, `pattern` constraints for codes, `maxItems: 10` on recentClicks, `format: uri` for URLs, `format: date-time` for timestamps).
- Tooling: OpenAPI schema validator (e.g., swagger-request-validator / openapi4j) run against MockMvc responses.
- Goal: ensure spec and implementation stay aligned (task-17).

## 2. Test Cases per API Endpoint

### 2.1 POST /api/links (operationId: createLink)

| ID | Scenario | Input | Expected |
|----|----------|-------|----------|
| POST-01 | Valid https URL | `{"longUrl":"https://example.com/a"}` | 201, body matches LinkResponse, code is 7 chars `[A-Za-z0-9]`, shortUrl contains code, longUrl echoed, createdAt is ISO-8601 |
| POST-02 | Valid http URL | `{"longUrl":"http://example.com"}` | 201 |
| POST-03 | URL at exactly 2048 chars | valid https URL of length 2048 | 201 |
| POST-04 | URL of 2049 chars | valid URL length 2049 | 400, ErrorResponse |
| POST-05 | Missing longUrl | `{}` | 400 |
| POST-06 | Null longUrl | `{"longUrl":null}` | 400 |
| POST-07 | Non-http scheme | `ftp://example.com` | 400 |
| POST-08 | Relative URL | `/path/only` | 400 |
| POST-09 | Malformed URL | `https://` or `https://exa mple.com` | 400 |
| POST-10 | Unknown extra field | `{"longUrl":"https://a.com","foo":1}` | 400 (additionalProperties false) |
| POST-11 | Empty body | no body | 400 |
| POST-12 | Invalid JSON | `{"longUrl":` | 400 ErrorResponse |
| POST-13 | Wrong content type | text/plain body | 415 or 400 per handler; ErrorResponse shape verified |
| POST-14 | Duplicate long URL submitted twice | same URL twice | 201 both times, distinct codes (no dedup assumed) |
| POST-15 | Response contains no IP/PII fields | any valid request | response keys limited to schema fields |

### 2.2 GET /api/links/{code}/stats (operationId: getLinkStats)

| ID | Scenario | Expected |
|----|----------|----------|
| STATS-01 | Known code, zero clicks | 200, totalClicks 0, recentClicks `[]` |
| STATS-02 | Known code, 1 click | 200, totalClicks 1, one ClickEvent |
| STATS-03 | Known code, 10 clicks | 200, totalClicks 10, recentClicks length 10 |
| STATS-04 | Known code, 25 clicks | totalClicks 25, recentClicks length exactly 10, newest first |
| STATS-05 | Ordering | timestamps descending across recentClicks |
| STATS-06 | Unknown code (valid pattern) | 404, ErrorResponse |
| STATS-07 | Code with invalid length (6 or 8 chars) | 400 or 404 (per design); ErrorResponse shape |
| STATS-08 | Code with illegal char (e.g., `abc-123`) | 400 or 404; ErrorResponse |
| STATS-09 | Case sensitivity | `ABCDEFG` vs `abcdefg` treated as distinct codes |
| STATS-10 | userAgent null when header absent | ClickEvent.userAgent is null |
| STATS-11 | userAgent present | ClickEvent.userAgent equals sent header |
| STATS-12 | Response contains no IP fields | keys limited to ClickEvent schema |

### 2.3 GET /{code} (operationId: redirectLink)

| ID | Scenario | Expected |
|----|----------|----------|
| REDIR-01 | Known code | 302, Location equals original longUrl, click recorded |
| REDIR-02 | Unknown code | 404, ErrorResponse, no click recorded |
| REDIR-03 | Click increments totalClicks | after redirect, stats totalClicks +1 |
| REDIR-04 | User-Agent captured | stats recentClicks[0].userAgent equals request UA |
| REDIR-05 | No User-Agent header | recorded click has userAgent null |
| REDIR-06 | Remote address not stored | verify no remote address in stored click or logs |
| REDIR-07 | Multiple sequential redirects | totalClicks equals count of redirects |
| REDIR-08 | Invalid code format | 404 or 400; ErrorResponse |
| REDIR-09 | Path collision with /api | `/api/links` GET not matched by redirect route; verify routing |

## 3. Design Task Test Cases

### task-1: Maven project init
- Build succeeds with `mvn verify` on Java 17; Spring Boot web, validation, test starters present.

### task-2: Domain model (ShortLink, ClickEvent)
- ShortLink rejects null code/longUrl/createdAt.
- ClickEvent requires timestamp; userAgent may be null.
- Invariant: code length 7 base62.

### task-3: ShortLinkRepository interface
- Compile-level verification; contract tests in-memory impl satisfy interface semantics (save, findByCode, existsByCode, recordClick, recentClicks, totalClicks).

### task-4: InMemoryShortLinkRepository (see section 4.2)

### task-5: ShortCodeGenerator (see section 4.1)

### task-6: LinkService (see section 4.3)

### task-7: URL validation (see section 4.1)

### task-8: DTOs and mapping
- Mapping ShortLink -> LinkResponse preserves fields; shortUrl built from base URL.
- Mapping ClickEvent -> ClickEvent response preserves timestamp and userAgent.
- Stats mapping limits recentClicks to 10.

### task-9: POST /api/links controller → see 2.1
### task-10: GET stats controller → see 2.2
### task-11: Redirect controller → see 2.3

### task-12: Global exception handler
- 400 validation errors produce ErrorResponse with status, error, message, timestamp.
- 404 unknown code produces ErrorResponse.
- Unexpected exception (inject failing service) yields 500 ErrorResponse without stack trace in body.

### task-13: No IP logging
- Logging configuration excludes remote address; log output captured during a request contains no `remoteAddr` / client IP (use `127.0.0.1` marker via MockMvc `.with(request -> {request.setRemoteAddr("10.1.2.3"); ...})` and assert absence in captured logs and stored state).

### task-14: Unit tests for generator, validation, retry → see 4.1 and 4.3
### task-15: Repository unit tests → see 4.2
### task-16: Integration tests → see section 2
### task-17: OpenAPI conformance → see section 1.3 and 5

## 4. Unit Test Detail

### 4.1 ShortCodeGenerator and URL Validation
- Generated code length is 7.
- All characters belong to `[A-Za-z0-9]`.
- 10,000 generated codes contain no duplicates (statistical sanity, not a guarantee).
- Uses SecureRandom (verify via injection or code review assertion).
- Valid: `https://a.co`, `http://localhost:8080/x?y=1`, length exactly 2048.
- Invalid: null, empty, whitespace, `ftp://`, `javascript:alert(1)`, `//host`, no host, length 2049, unicode-invalid hosts.

### 4.2 InMemoryShortLinkRepository
- save then findByCode returns same entity.
- findByCode unknown returns empty.
- recordClick increments totalClicks atomically; 100 threads × 100 clicks yields totalClicks 10,000.
- Bounded deque: after 25 clicks, recentClicks size is 10 and contains the last 10, newest first.
- Concurrent clicks do not corrupt deque (size ≤ 10, no nulls).
- Click on unknown code is rejected or no-op per design; asserted explicitly.

### 4.3 LinkService
- Create succeeds on first attempt when no collision.
- Collision retry: generator stub returns an existing code twice then a fresh one → succeeds on 3rd attempt.
- Bounded attempts: generator always collides → throws after max attempts (no infinite loop); verify attempt count equals configured maximum.
- lookup returns Optional.empty for unknown.
- recordClick delegates to repository and updates totals.

## 5. Edge Cases and Error Scenarios
- Concurrent creation of many links does not produce duplicate codes.
- Concurrent redirects on same code: totalClicks exactly equals number of requests.
- Very long user agent string (e.g., 4096 chars) is accepted or truncated per design; not crash.
- Null/absent User-Agent handled (userAgent null).
- Request body with BOM or trailing whitespace in URL: rejected or trimmed per design, asserted.
- Stats endpoint called with 7-char code that is valid pattern but never created → 404.
- 500 path: simulated repository failure returns 500 ErrorResponse with no internal details.
- Redirect HTTP status is exactly 302 (not 301/307).

## 6. Test Data Requirements
- Valid long URLs: `https://example.com`, `http://example.org/path?q=1`, a 2048-char generated URL (`https://example.com/` + 'a' repeated).
- Invalid URLs: listed in 4.1.
- Pre-seeded codes for stats/redirect tests: created via POST in test setup or via repository seeding helper.
- Concurrency fixtures: ExecutorService with 100 threads, CountDownLatch for synchronized start.
- User-Agent samples: `Mozilla/5.0 (test)`, absent, 4096-char string.
- Remote address sample for no-IP assertions: `10.1.2.3`.
- Test isolation: repository reset between tests (new instance or @BeforeEach clear).

## 7. Acceptance Criteria
- All endpoints in `design/openapi.yaml` (`createLink`, `getLinkStats`, `redirectLink`) have passing positive and negative integration tests.
- Every response status code declared in the spec (201, 302, 200, 400, 404) is exercised by at least one test.
- Error responses across 400/404/500 conform to ErrorResponse schema.
- Generated short codes match `^[A-Za-z0-9]{7}$` in 100% of generated samples.
- recentClicks never exceeds 10 items and is ordered newest first.
- Concurrent click recording yields exact totals under load test.
- No remote IP address is stored in any model or emitted in logs (verified by test).
- Collision retry is bounded and terminates with an error after max attempts.
- Build (`mvn verify`) passes on Java 17 with all unit, integration, and contract tests green.
- README documents all three endpoints and matches the OpenAPI spec (task-17).
