# URL Shortener Prototype API

## Overview

The URL Shortener Prototype is a public, unauthenticated API for creating short links, redirecting short links to their original URLs while counting clicks, and reading per-link analytics.

- Base URL (local): `http://localhost:8080`
- Full specification: `design/openapi.yaml` (OpenAPI 3.1.0)
- Version: 0.1.0

## Authentication

None. All endpoints are public.

## Rate Limiting

Not implemented in this prototype.

## Endpoints

### 1. Create a short link

`POST /api/links`

Request body (`CreateLinkRequest`):

| Field   | Type   | Required | Constraints                          |
|---------|--------|----------|--------------------------------------|
| longUrl | string | yes      | Absolute http or https URL, max 2048 chars |

No additional properties are accepted.

Example request:

```bash
curl -X POST http://localhost:8080/api/links \
  -H 'Content-Type: application/json' \
  -d '{"longUrl": "https://example.com/some/very/long/path"}'
```

Example response (`201 Created`, `LinkResponse`):

```json
{
  "code": "aB3xK9p",
  "shortUrl": "http://localhost:8080/aB3xK9p",
  "longUrl": "https://example.com/some/very/long/path",
  "createdAt": "2024-05-01T12:00:00Z"
}
```

Errors: `400` for malformed input or invalid URL (`ErrorResponse`).

### 2. Redirect a short link

`GET /{code}`

- `code`: 7 characters, matching `^[A-Za-z0-9]{7}$`.
- Records a click for the link.

Example request:

```bash
curl -i http://localhost:8080/aB3xK9p
```

Example response (`302 Found`):

```
HTTP/1.1 302 Found
Location: https://example.com/some/very/long/path
```

Errors: `400` for malformed code, `404` for unknown code (`ErrorResponse`).

### 3. Get link analytics

`GET /api/links/{code}/analytics`

- `code`: 7 characters, matching `^[A-Za-z0-9]{7}$`.

Example request:

```bash
curl http://localhost:8080/api/links/aB3xK9p/analytics
```

Example response (`200 OK`, `AnalyticsResponse`):

```json
{
  "code": "aB3xK9p",
  "longUrl": "https://example.com/some/very/long/path",
  "totalClicks": 42,
  "recentClicks": [
    {
      "timestamp": "2024-05-01T12:05:00Z",
      "userAgent": "Mozilla/5.0"
    },
    {
      "timestamp": "2024-05-01T12:04:10Z",
      "userAgent": null
    }
  ]
}
```

`recentClicks` contains up to the last 10 clicks, most recent first. `totalClicks` is the all-time count.

Errors: `400` for malformed code, `404` for unknown code (`ErrorResponse`).

## Schemas

### LinkResponse

| Field     | Type            | Notes                     |
|-----------|-----------------|---------------------------|
| code      | string          | 7 alphanumeric characters |
| shortUrl  | string (uri)    | Full short URL            |
| longUrl   | string (uri)    | Original URL              |
| createdAt | string (date-time) | ISO 8601 timestamp     |

### AnalyticsResponse

| Field        | Type                 | Notes                              |
|--------------|----------------------|------------------------------------|
| code         | string               | 7 alphanumeric characters          |
| longUrl      | string (uri)         | Original URL                       |
| totalClicks  | integer (int64, >= 0)| All-time click count               |
| recentClicks | array of ClickEvent  | Max 10 items, most recent first    |

### ClickEvent

| Field     | Type               | Notes                       |
|-----------|--------------------|-----------------------------|
| timestamp | string (date-time) | Time of the click           |
| userAgent | string, nullable   | Client User-Agent, if sent  |

### ErrorResponse

| Field   | Type    | Notes                          |
|---------|---------|--------------------------------|
| status  | integer | HTTP status code               |
| error   | string  | Error category                 |
| message | string  | Human-readable description     |

## Error Codes

| Status | Meaning                                          | Endpoints                         |
|--------|--------------------------------------------------|-----------------------------------|
| 400    | Malformed input, invalid URL, or malformed code  | POST /api/links, GET /{code}, GET analytics |
| 404    | Unknown short code                               | GET /{code}, GET analytics        |

Example error response:

```json
{
  "status": 404,
  "error": "Not Found",
  "message": "Short code not found: aB3xK9p"
}
```

## Prototype Limitations

- Storage is in-memory only; data is lost on restart.
- No authentication or authorization.
- No data retention policy.
- No rate limiting.
- Client IP addresses are neither logged nor persisted.
