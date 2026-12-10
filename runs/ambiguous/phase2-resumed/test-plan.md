# Test Plan: URL Shortener with Domain Blocklist

## 1. Test Strategy Overview

### Unit Tests
- `DomainBlocklistService` (task-10): host extraction, exact and subdomain matching, case-insensitivity, whitespace/empty config entries, null host, empty configuration.
- `LinkService.create` (task-11): validation of targetUrl, blocklist rejection, allowed creation, shortCode generation, persistence via repository.
- `LinkRepository` (in-memory, ConcurrentHashMap): save/find by shortCode, missing key behavior.

### Integration Tests
- `POST /api/links` with `app.blocked-domains` set (task-12): 201 for allowed, 400 for blocked, 400 for malformed input.
- `GET /{shortCode}` and existing-link behavior (task-13): 302 with Location header, 404 for missing, existing links unaffected by blocklist changes.

### Contract Tests
- Validate responses against `design/openapi.yaml`: `Link` schema on 201, `ErrorResponse` schema on 400/404, `Location` header on 302, request body conforming to `CreateLinkRequest` (`targetUrl` required, format uri, maxLength 2048).

## 2. Test Cases per API Endpoint

### POST /api/links (operationId: createLink)
| ID | Scenario | Expected |
|----|----------|----------|
| POST-01 | Valid allowed targetUrl (e.g. https://example.com/page) | 201, body matches `Link` with shortCode, targetUrl, createdAt |
| POST-02 | Exact blocked host (blocked-domains=evil.com, url https://evil.com/x) | 400, `ErrorResponse` status=400 |
| POST-03 | Subdomain of blocked host (https://a.b.evil.com) | 400 |
| POST-04 | Host differs by case (https://EVIL.com) | 400 |
| POST-05 | Similar but non-subdomain host (https://notevil.com) | 201 |
| POST-06 | Parent of blocked domain (blocked=sub.evil.com, url https://evil.com) | 201 |
| POST-07 | Missing targetUrl field | 400 |
| POST-08 | Malformed URI (e.g. "not a url") | 400 |
| POST-09 | targetUrl exceeds 2048 characters | 400 |
| POST-10 | Non-JSON or wrong content type | 400/415 per framework; must not be 201 |
| POST-11 | Empty body | 400 |
| POST-12 | Blocklist empty/unset, previously blocked host | 201 |
| POST-13 | Two creations for same URL produce distinct shortCodes | 201 both, codes differ |

### GET /{shortCode} (operationId: redirectLink)
| ID | Scenario | Expected |
|----|----------|----------|
| GET-01 | Existing shortCode from allowed link | 302, Location equals targetUrl |
| GET-02 | Unknown shortCode | 404, `ErrorResponse` |
| GET-03 | Link created before blocklist was configured still redirects | 302 |
| GET-04 | Blocked-domain rejection does not create a redirectable link | 404 for the would-be code |

## 3. Test Cases per Design Task

- **task-1** Maven skeleton: project builds on Java 17; web, validation, test dependencies resolve; context starts.
- **task-2** Link record: shortCode, targetUrl, createdAt populated; immutability and equality.
- **task-3** In-memory repository: save/find round trip, concurrent saves do not lose entries.
- **task-4** Config binding: default empty; values trimmed, empty entries filtered, lowercased. Tests: " Evil.COM , ,foo " yields ["evil.com","foo"].
- **task-5** DomainBlocklistService: see unit cases below.
- **task-6** LinkService.create: see unit cases below.
- **task-7** Controller returns 201 and delegates to LinkService (covered by POST-01).
- **task-8** Redirect endpoint: 302 with Location; 404 when missing (GET-01, GET-02).
- **task-9** Exception handler: blocked and malformed inputs produce 400 with ErrorResponse JSON (POST-02, POST-07, POST-08).
- **task-10** DomainBlocklistService unit tests:
  - exact match blocked
  - subdomain match blocked
  - case-insensitive match
  - whitespace and empty entries ignored
  - null host returns not blocked (or rejected as malformed, per implementation)
  - empty configuration blocks nothing
- **task-11** LinkService unit tests: blocked target throws, allowed target persists and returns Link, invalid URL rejected before blocklist check.
- **task-12** Integration tests for POST with blocklist (POST-01 to POST-07, POST-12).
- **task-13** Redirect and existing-link integration tests (GET-01 to GET-04).
- **task-14** README documentation: property name, default, matching semantics (exact and subdomain, case-insensitive) present and accurate.

## 4. Edge Cases and Error Scenarios
- Host with port (https://evil.com:8443/x) must still match blocked `evil.com`.
- Host with userinfo (https://user@evil.com) must match.
- IDN or trailing dot host (evil.com.) — document expected behavior.
- Blocked entry with leading dot or wildcard (`*.evil.com`) — define and test expected normalization.
- URL with blocked string in path or query only (https://good.com/evil.com) must NOT be blocked.
- Concurrent creation requests for the same blocked and allowed URLs.
- shortCode lookup with special characters or path traversal-like input returns 404, not 500.
- Config property with only whitespace or only commas yields empty blocklist.

## 5. Test Data Requirements
- Blocklist configurations: empty, single domain (`evil.com`), multiple domains with whitespace and empty entries (" Evil.com , ,bad.org "), subdomain-specific entry (`sub.evil.com`).
- Target URLs: allowed (`https://example.com`), exact blocked (`https://evil.com/path`), subdomain blocked (`https://a.evil.com`), lookalike (`https://notevil.com`), port/userinfo variants, path-only mention, 2048-char URL, 2049-char URL.
- Malformed inputs: empty string, plain text, missing scheme, null JSON values.
- Pre-seeded links in the repository for redirect and persistence tests.

## 6. Acceptance Criteria
- All POST /api/links scenarios return status codes and bodies exactly as defined in `openapi.yaml`.
- Any target URL whose host equals or is a subdomain of a configured blocked domain (case-insensitive) is rejected with 400 and an `ErrorResponse`.
- Lookalike hosts (`notevil.com`) and parent domains are not rejected.
- With no `app.blocked-domains` configured, all well-formed URLs are accepted.
- Redirect behavior for existing links is unchanged; links created before or after config changes still redirect with 302.
- Unknown shortCodes return 404 with `ErrorResponse`.
- Unit and integration test suites pass; blocklist and creation paths have coverage of all listed cases.
- README documents `app.blocked-domains`, its default, and matching semantics.