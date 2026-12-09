# URL Shortener API

## Overview

The URL Shortener API is a prototype public REST API for creating short links, redirecting short codes to their target URLs, and reading per-link click analytics.

Base URL (local): `http://localhost:8080`

## Authentication

No authentication is required in this prototype.

## Rate Limiting

No rate limiting is currently enforced.

## Endpoints

### Create a short link

`POST /api/links`

Request body:

```json
{
  "longUrl": "https://example.com/some/very/long/path"
}
```

Constraints:
- `longUrl` is required, must be an absolute `http` or `https` URL, and at most 2048 characters.
- No additional properties are accepted.

Response `201 Created`:

```json
{
  "shortCode": "aB3xK9z",
  "shortUrl": "http://localhost:8080/aB3xK9z",
  "longUrl": "https://example.com/some/very/long/path",
  "createdAt": "2024-05-01T12:00:00Z"
}
```

Example:

```bash
curl -X POST http://localhost:8080/api/links \
  -H "Content-Type: application/json" \
  -d '{"longUrl":"https://example.com/some/very/long/path"}'
```

Response `400 Bad Request` for an invalid long URL (see [Error Responses](#error-responses)).

### Redirect to the long URL

`GET /{shortCode}`

`shortCode` is a 7-character, case-sensitive alphanumeric code (`^[A-Za-z0-9]{7}$`).

Each successful call records a click.

Response `302 Found`:
- `Location` header contains the target long URL.

Example:

```bash
curl -i http://localhost:8080/aB3xK9z
```

Response `404 Not Found` for an unknown short code.

### Get link analytics

`GET /api/links/{shortCode}/analytics`

Response `200 OK`:

```json
{
  "shortCode": "aB3xK9z",
  "totalClicks": 42,
  "recentClicks": [
    {
      "timestamp": "2024-05-01T12:05:00Z",
      "userAgent": "Mozilla/5.0"
    },
    {
      "timestamp": "2024-05-01T12:01:00Z",
      "userAgent": null
    }
  ]
}
```

- `totalClicks`: total number of recorded clicks for the link.
- `recentClicks`: up to 10 most recent clicks, newest first.
- `userAgent`: sanitized and truncated to 512 characters; may be `null`.

Example:

```bash
curl http://localhost:8080/api/links/aB3xK9z/analytics
```

Response `404 Not Found` for an unknown short code.

## Error Responses

All errors use the `ErrorResponse` shape:

```json
{
  "status": 404,
  "error": "Not Found",
  "message": "Short code not found"
}
```

| Status | Meaning | When |
|--------|---------|------|
| 400 | Bad Request | Invalid or missing `longUrl`, malformed input |
| 404 | Not Found | Unknown short code on redirect or analytics |
| 500 | Internal Server Error | Unexpected server failure |

## Schemas

- `CreateLinkRequest`: `longUrl` (string, uri, max 2048)
- `LinkResponse`: `shortCode`, `shortUrl`, `longUrl`, `createdAt`
- `AnalyticsResponse`: `shortCode`, `totalClicks`, `recentClicks` (max 10)
- `ClickEvent`: `timestamp`, `userAgent` (nullable, max 512)
- `ErrorResponse`: `status`, `error`, `message`

The full machine-readable contract is in `design/openapi.yaml`.
