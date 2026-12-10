# URL Shortener API

## Overview

The URL Shortener API lets clients create short links that redirect to a target URL. Target URLs whose host matches a configured blocklist domain (or any subdomain of it) are rejected on creation.

Base URL: `http://localhost:8080`

## Authentication

No authentication is required.

## Rate Limiting

No rate limiting is currently defined.

## Endpoints

### Create a short link

`POST /api/links`

Request body (`CreateLinkRequest`):

| Field | Type | Required | Description |
|-----------|--------|----------|-------------|
| targetUrl | string | yes | Absolute URI, max 2048 characters. Host must not match a blocked domain. |

Example request:

```bash
curl -X POST http://localhost:8080/api/links \
 -H 'Content-Type: application/json' \
 -d '{"targetUrl": "https://example.com/some/page"}'
```

Response `201 Created` (`Link`):

```json
{
 "shortCode": "aB3xY9",
 "targetUrl": "https://example.com/some/page",
 "createdAt": "2024-05-01T12:00:00Z"
}
```

Response `400 Bad Request` (malformed input or blocked domain):

```json
{
 "status": 400,
 "message": "Target URL domain is blocked",
 "timestamp": "2024-05-01T12:00:00Z"
}
```

### Redirect to target URL

`GET /{shortCode}`

Path parameter:

| Name | Type | Required | Description |
|-----------|--------|----------|-------------|
| shortCode | string | yes | Short code returned by the create endpoint |

Example request:

```bash
curl -i http://localhost:8080/aB3xY9
```

Response `302 Found`:

```
HTTP/1.1 302 Found
Location: https://example.com/some/page
```

Response `404 Not Found` (unknown short code):

```json
{
 "status": 404,
 "message": "Short link not found",
 "timestamp": "2024-05-01T12:00:00Z"
}
```

## Error Responses

All errors use the `ErrorResponse` shape:

| Field | Type | Description |
|-----------|---------|-------------|
| status | integer | HTTP status code |
| message | string | Human-readable error message |
| timestamp | string | ISO-8601 date-time (optional) |

| Status | Meaning |
|--------|---------|
| 400 | Malformed input, or target URL host is on the blocklist |
| 404 | Short code not found |

## Blocklist Behavior

A target URL is rejected when its host equals a blocked domain or is a subdomain of one (case-insensitive). For example, if `example.org` is blocked, `https://example.org/x` and `https://a.example.org/x` are both rejected, while `https://notexample.org/x` is allowed. Existing links are not affected when the blocklist changes.
