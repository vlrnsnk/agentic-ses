# Test Plan: URL Shortener API

## 1. Test Strategy Overview

The test strategy is layered across three levels:

- **Unit tests** (task-17): Short code generator, URL validator, user agent sanitizer, LinkService, RedirectService, AnalyticsService, and the in-memory LinkRepository / ClickRepository (including concurrency tests). Dependencies are isolated; no Spring context is loaded.
- **Integration tests** (task-18): Spring MVC tests using MockMvc against the real controllers, global exception handler, services, and in-memory repositories. Covers the HTTP contract for `POST /api/links`, `GET /{shortCode}`, `GET /api/links/{shortCode}/analytics`, and error paths.
- **Contract tests**: Responses are validated against `design/openapi.yaml` (status codes, required fields, field formats, `maxItems`, `maxLength`, `pattern`, `additionalProperties: false`).

Tooling: JUnit 5, Spring Boot Test, MockMvc, AssertJ, and an OpenAPI validator (e.g., swagger-request-validator or springdoc-based schema checks). Concurrency tests use `ExecutorService` with `CountDownLatch` to start threads simultaneously.

## 2. Test Cases per API Endpoint

### 2.1 POST /api/links (operationId: createLink)

Positive:
- TC-CL-01: Valid `https://example.com/path` returns 201 with `shortCode` (7 chars, `^[A-Za-z0-9]{7}$`), `shortUrl` (base URL + `/` + shortCode), `longUrl` equal to input, and `createdAt` in ISO-8601 date-time.
- TC-CL-02: Valid `http://example.com` returns 201.
- TC-CL-03: URL of exactly 2048 characters is accepted.
- TC-CL-04: Two identical long URLs produce two distinct short codes.
- TC-CL-05: Response Content-Type is `application/json`.

Negative (expect 400 with ErrorResponse `status`, `error`, `message`):
- TC-CL-06: Missing `longUrl` field.
- TC-CL-07: `longUrl` is null.
- TC-CL-08: `longUrl` is empty string or whitespace.
- TC-CL-09: Relative URL (`/foo`, `example.com`).
- TC-CL-10: Unsupported scheme (`ftp://`, `javascript:alert(1)`, `file:///etc/passwd`, `mailto:`).
- TC-CL-11: URL of 2049 characters is rejected (maxLength 2048).
- TC-CL-12: Malformed URL (`http://`, `http://exa mple.com`).
- TC-CL-13: Additional unknown property in body (`additionalProperties: false`) is rejected.
- TC-CL-14: Malformed JSON body returns 400.
- TC-CL-15: `longUrl` as non-string type (number, boolean, object) returns 400.
- TC-CL-16: Request with no body returns 400.

### 2.2 GET /{shortCode} (operationId: redirectLink)

Positive:
- TC-RD-01: Existing code returns 302 with `Location` header equal to the original `longUrl`.
- TC-RD-02: Each successful redirect records exactly one click (verified via analytics).
- TC-RD-03: Short code lookup is case-sensitive: `abc1234` and `ABC1234` are distinct.

Negative:
- TC-RD-04: Unknown valid-format code returns 404 with ErrorResponse.
- TC-RD-05: Code of wrong length (6 or 8 chars) returns 400 or 404 per handler mapping; behavior must be consistent and documented.
- TC-RD-06: Code with invalid characters (`abc-123`, `abc_123`, `abc 123`) is rejected.
- TC-RD-07: Redirect request with a `User-Agent` header records that agent on the click.
- TC-RD-08: Request without `User-Agent` header records click with null `userAgent`.

### 2.3 GET /api/links/{shortCode}/analytics (operationId: getLinkAnalytics)

Positive:
- TC-AN-01: Newly created link returns 200 with `totalClicks: 0` and empty `recentClicks`.
- TC-AN-02: After N clicks (N < 10), `totalClicks == N` and `recentClicks` has N items.
- TC-AN-03: After 15 clicks, `totalClicks == 15` and `recentClicks` has exactly 10 items.
- TC-AN-04: `recentClicks` is ordered newest first (timestamps non-increasing).
- TC-AN-05: `shortCode` in response equals requested code.
- TC-AN-06: `userAgent` values longer than 512 chars are truncated to 512 in the response.
- TC-AN-07: Null `userAgent` serializes as JSON null.

Negative:
- TC-AN-08: Unknown code returns 404 with ErrorResponse.
- TC-AN-09: Invalid code format returns 400 or 404 consistently.

### 2.4 Global error handling
- TC-ER-01: All error responses include `status`, `error`, `message` fields.
- TC-ER-02: Unexpected exception returns 500 with ErrorResponse and no stack trace leaked.
- TC-ER-03: `status` in body matches HTTP status code.

## 3. Test Cases per Design Task

- task-1 (Maven/Spring setup): Application context loads; Java 17 target verified.
- task-2 (Link, Click models): Equality/immutability of models; `Click` holds timestamp and sanitized userAgent.
- task-3 (repository interfaces): Contract tests shared by both in-memory implementations.
- task-4 (InMemoryLinkRepository): save/find by code; find unknown returns empty; duplicate code save rejected or overwritten per design; concurrent saves of distinct codes all persisted (no lost updates).
- task-5 (InMemoryClickRepository): Bounded history evicts oldest beyond retention limit; total count remains accurate after eviction; concurrent appends yield exact total count (atomic counter); recent-N query returns newest first.
- task-6 (generator): Output length 7, alphabet `[A-Za-z0-9]` only; 100k generations show no unexpected duplicates at a reasonable rate; collision retry invoked when repository reports existing code (mocked repo); exhaustion of retries throws error mapped to 500.
- task-7 (URL validator): Accepts http/https absolute URLs; rejects other schemes, relative, malformed, >2048 chars, null, blank.
- task-8 (LinkService create): Persists link, returns populated model; invokes generator and validator; invalid URL throws before persistence.
- task-9 (RedirectService): Resolves code, records click synchronously before returning target URL; unknown code throws not-found; click recorded even when called concurrently.
- task-10 (AnalyticsService): Returns total and last 10 newest first; unknown code throws not-found; zero-click link returns zero.
- task-11 (user agent sanitization): Strips control characters; truncates to 512; null/blank handling defined and tested; preserves normal UA strings.
- task-12 (LinkController): Delegates to LinkService; returns 201 and body per schema (see TC-CL).
- task-13 (RedirectController): Returns 302 with Location; records user agent (see TC-RD).
- task-14 (AnalyticsController): Returns 200 with AnalyticsResponse (see TC-AN).
- task-15 (exception handler): Maps validation to 400, not-found to 404, unexpected to 500; body matches ErrorResponse (see TC-ER).
- task-16 (configuration): Base URL property used for `shortUrl`; retention bounds bind from properties and default when absent; invalid bounds (zero, negative) rejected at startup.
- task-17 (unit suite): Covers all above unit cases plus concurrency tests.
- task-18 (integration suite): Covers all endpoint cases via MockMvc.
- task-19 (docs): OpenAPI file is valid YAML and matches implemented paths; README run instructions executable.

## 4. Edge Cases and Error Scenarios

- Code collision during generation: retry succeeds within limit; exhaustion yields 500.
- Click history eviction boundary: exactly at retention limit and one beyond.
- Concurrent redirects and analytics reads: analytics total never decreases; recentClicks never exceeds 10 items.
- Concurrent link creation: no duplicate short codes across threads.
- URL at boundary lengths: 2047, 2048, 2049 characters.
- Percent-encoded and IDN hostnames in long URL.
- Very long User-Agent header (>512 chars) truncated, not rejected.
- User-Agent containing control characters or newlines sanitized.
- Path traversal or special characters in shortCode path variable rejected.
- HEAD/OPTIONS requests to `/{shortCode}` behavior documented.
- Reserved paths (`/api/...`) are not captured by the `/{shortCode}` mapping in ways that break routing.

## 5. Test Data Requirements

- Valid long URLs: `https://example.com`, `http://example.org/a/b?x=1#frag`, a 2048-char URL built by padding a query string, a 2049-char URL.
- Invalid URLs: `""`, `"   "`, `null`, `"example.com"`, `"/relative"`, `"ftp://x.com"`, `"javascript:alert(1)"`, `"http://"`, `"http://exa mple.com"`.
- Short codes: a code returned by create (dynamic), `"AAAAAAA"`, `"aaaaaaa"`, 6-char, 8-char, `"abc-123"`.
- User agents: normal Chrome/Firefox strings, 600-char string, string with `\r\n\t` and control characters, empty string, absent header.
- Click volumes: 0, 1, 9, 10, 11, 15, and retention-limit+1 for eviction tests.
- Concurrency: 8–32 threads, 1000+ operations per thread.
- Configuration: base URL `http://localhost:8080` and an alternate host; retention bounds valid and invalid values.

## 6. Acceptance Criteria

- All endpoints in `openapi.yaml` (`createLink`, `redirectLink`, `getLinkAnalytics`) have passing positive and negative integration tests.
- Every response body validates against its OpenAPI schema, including `maxLength`, `maxItems`, `pattern`, and `additionalProperties: false`.
- Create returns 201; redirect returns 302 with correct `Location`; analytics returns 200; error cases return the documented codes (400, 404) and 500 for unexpected failures.
- Analytics `recentClicks` is capped at 10 and ordered newest first; `totalClicks` is accurate under concurrency.
- Generated short codes are always 7 alphanumeric characters and unique across concurrent creation.
- URL validation rejects all non-http(s), relative, malformed, blank, null, and over-2048 inputs.
- User agents are sanitized and truncated to 512 characters.
- Unit and integration test suites pass in CI with no flaky concurrency tests (repeated runs stable).
- README documents how to run the app and tests, and known risks (in-memory storage, no persistence, unbounded-growth mitigations, no auth/rate limiting) are listed.
