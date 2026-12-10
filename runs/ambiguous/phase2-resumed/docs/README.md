# URL Shortener

## Overview

A simple REST service for creating short links that redirect to target URLs. Target URLs whose host is on a configured blocklist (or a subdomain of a blocked domain) are rejected.

Technology: Java 17, Spring Boot (web, validation). Storage is in-memory.

## Quick Start

```bash
./mvnw spring-boot:run
```

The service listens on `http://localhost:8080`.

Create a link:

```bash
curl -X POST http://localhost:8080/api/links \
 -H 'Content-Type: application/json' \
 -d '{"targetUrl": "https://example.com"}'
```

Follow a link:

```bash
curl -i http://localhost:8080/<shortCode>
```

## API Reference Summary

| Method | Path | Description | Success |
|--------|---------------|------------------------------------|---------|
| POST | /api/links | Create a short link | 201 |
| GET | /{shortCode} | Redirect to the target URL | 302 |

Errors: `400` for malformed input or blocked domain, `404` for unknown short codes. See [API.md](API.md) for full details.

## Configuration

| Property | Default | Description |
|----------------------------|---------|-------------|
| `app.blocked-domains` | (empty) | Comma-separated list of blocked domains. Entries are trimmed, lowercased, and empty entries are ignored. A host matches if it equals a blocked domain or is a subdomain of it. |

Example `application.properties`:

```properties
app.blocked-domains=example.org,malware.test
```

Or via environment variable:

```bash
APP_BLOCKED_DOMAINS=example.org,malware.test ./mvnw spring-boot:run
```

When the property is unset or empty, no domains are blocked.
