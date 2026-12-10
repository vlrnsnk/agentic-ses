# URL Shortener Prototype API

## Overview

The URL Shortener Prototype API is a public, unauthenticated service for creating short links, redirecting short codes to their original URLs, and reading per-link analytics.

- Base URL (local): `http://localhost:8080`
- Content type: `application/json`
- Authentication: none
- Rate limiting: none

## Endpoints

### Create a short link

`POST /api/links`

Request body:

```json
{
  "longUrl": "https://example.com/some/very/long/path"
}
```

Constraints on `longUrl`:
- Must be an absolute `http` or `https` URL
- Maximum length 2048 characters
- Unknown properties are rejected

Response `201 Created`:

```json
{
  "code": "aB3xY9z",
  "shortUrl": "http://localhost:8080/aB3xY9z",
  "longUrl": "https://example.com/some/very/long/path",
  "createdAt": "2024-05-01T12:00:00Z"
}
```

Example:

```bash
curl -i -X POST http://localhost:8080/api/links \
  -H 'Content-Type: application/json' \
  -d '{"longUrl":"https://example.com/some/very/long/path"}'
```

### Get link analytics

`GET /api/links/{code}/stats`

`code` is a 7-character case-sensitive alphanumeric string.

Response `200 OK`:

```json
{
  "code": "aB3xY9z",
  "longUrl": "https://example.com/some/very/long/path",
  "totalClicks": 42,
  "recentClicks": [
    {
      "timestamp": "2024-05-01T12:05:00Z",
      "userAgent": "Mozilla/5.0"
    }
  ]
}
```

- `recentClicks` contains at most the 10 most recent clicks, newest first.
- `userAgent` may be `null`. No IP addresses are recorded.

Example:

```bash
curl http://localhost:8080/api/links/aB3xY9z/stats
```

### Redirect to the long URL

`GET /{code}`

Response `302 Found` with a `Location` header containing the original long URL. Each successful redirect records a click (timestamp and User-Agent only).

```bash
curl -i http://localhost:8080/aB3xY9z
```

## Error Responses

All errors use the `ErrorResponse` shape:

```json
{
  "status": 404,
  "error": "Not Found",
  "message": "No link found for code aB3xY9z",
  "timestamp": "2024-05-01T12:10:00Z"
}
```

| Status | Meaning | Where |
|--------|---------|-------|
| 400 | Invalid or malformed URL / request body | `POST /api/links` |
| 404 | Unknown short code | `GET /api/links/{code}/stats`, `GET /{code}` |
| 500 | Unexpected server error | any |

## Data Model

- **LinkResponse**: `code`, `shortUrl`, `longUrl`, `createdAt`
- **LinkStatsResponse**: `code`, `longUrl`, `totalClicks`, `recentClicks`
- **ClickEvent**: `timestamp`, `userAgent` (nullable)
- **ErrorResponse**: `status`, `error`, `message`, `timestamp`

## Privacy

Click tracking records only the timestamp and User-Agent. IP addresses are neither read nor logged.

## Notes

This is a prototype. Storage is in-memory, so data does not survive restarts.
