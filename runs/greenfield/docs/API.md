# URL Shortener API

## Overview

The URL Shortener API is a public, unauthenticated prototype service that converts long URLs into short, 7-character codes and redirects visitors to the original URL. Click analytics (timestamp and User-Agent only) are recorded for each redirect.

> **Note:** Storage is in-memory. All data is lost when the service restarts. See the README for limitations.

**Base URL:** `http://localhost:8080`

## Authentication

None. All endpoints are publicly accessible.

## Rate Limiting

No rate limiting is currently implemented.

## Short Code Format

- Exactly 7 characters
- Case-sensitive alphanumeric (`A-Z`, `a-z`, `0-9`)
- System-generated only; custom aliases are not supported
- Each create request always generates a new code (no deduplication)

## Endpoints

### 1. Create a Short Link

`POST /api/links`

Creates a short link for a long URL.

**Request body**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `longUrl` | string | yes | Absolute `http` or `https` URL |

No additional properties are permitted.

**Example request**

```bash
curl -X POST http://localhost:8080/api/links \
 -H 'Content-Type: application/json' \
 -d '{"longUrl": "https://example.com/some/very/long/path?query=1"}'
```

**Example response: `201 Created`**

```json
{
 "code": "aB3xY9z",
 "longUrl": "https://example.com/some/very/long/path?query=1",
 "shortUrl": "http://localhost:8080/aB3xY9z",
 "createdAt": "2024-05-01T12:00:00Z"
}
```

**Error: `400 Bad Request`** (invalid or non-http(s) URL)

```json
{
 "status": 400,
 "message": "longUrl must be a valid absolute http or https URL"
}
```

---

### 2. Redirect a Short Code

`GET /{code}`

Redirects to the original long URL with HTTP 302. A click is recorded synchronously before the response is returned.

**Path parameter**

| Name | Pattern | Description |
|------|---------|-------------|
| `code` | `^[A-Za-z0-9]{7}$` | Short code |

**Example request**

```bash
curl -i http://localhost:8080/aB3xY9z
```

**Example response: `302 Found`**

```
HTTP/1.1 302 Found
Location: https://example.com/some/very/long/path?query=1
```

**Error: `404 Not Found`** (unknown code)

```json
{
 "status": 404,
 "message": "Short code not found"
}
```

---

### 3. Get Link Analytics

`GET /api/links/{code}/analytics`

Returns the total click count and up to the last 10 clicks, most recent first. Each click includes only a timestamp and User-Agent; IP addresses are never stored.

**Path parameter**

| Name | Pattern | Description |
|------|---------|-------------|
| `code` | `^[A-Za-z0-9]{7}$` | Short code |

**Example request**

```bash
curl http://localhost:8080/api/links/aB3xY9z/analytics
```

**Example response: `200 OK`**

```json
{
 "code": "aB3xY9z",
 "totalClicks": 3,
 "recentClicks": [
 {
 "timestamp": "2024-05-01T12:05:10Z",
 "userAgent": "Mozilla/5.0"
 },
 {
 "timestamp": "2024-05-01T12:03:44Z",
 "userAgent": null
 }
 ]
}
```

**Error: `404 Not Found`** (unknown code)

```json
{
 "status": 404,
 "message": "Short code not found"
}
```

---

## Schemas

### CreateLinkRequest
| Field | Type | Constraints |
|-------|------|-------------|
| `longUrl` | string (uri) | Required; pattern `^https?://.+` |

### ShortLink
| Field | Type | Description |
|-------|------|-------------|
| `code` | string | 7-char alphanumeric code |
| `longUrl` | string (uri) | Original URL |
| `shortUrl` | string (uri) | Full short URL |
| `createdAt` | string (date-time) | ISO-8601 creation time |

### Click
| Field | Type | Description |
|-------|------|-------------|
| `timestamp` | string (date-time) | Time of the click |
| `userAgent` | string \| null | User-Agent header, if present |

### LinkAnalytics
| Field | Type | Description |
|-------|------|-------------|
| `code` | string | Short code |
| `totalClicks` | integer (int64) | Total clicks, minimum 0 |
| `recentClicks` | array of Click | Max 10 items, most recent first |

### ErrorResponse
| Field | Type | Description |
|-------|------|-------------|
| `status` | integer | HTTP status code |
| `message` | string | Human-readable error message |

## Error Codes Summary

| Status | Meaning | Endpoints |
|--------|---------|-----------|
| 302 | Redirect to long URL | `GET /{code}` |
| 201 | Short link created | `POST /api/links` |
| 200 | Analytics returned | `GET /api/links/{code}/analytics` |
| 400 | Invalid long URL | `POST /api/links` |
| 404 | Unknown short code | `GET /{code}`, `GET /api/links/{code}/analytics` |
| 500 | Unexpected server error | Any |

