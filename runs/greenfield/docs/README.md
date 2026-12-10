# URL Shortener Prototype

## Overview

A lightweight Java 17 / Spring Boot prototype of a URL shortener. It creates 7-character base62 short codes for absolute http/https URLs, redirects visitors, and tracks per-link click totals with the 10 most recent clicks.

## Quick Start

Prerequisites: Java 17+, Maven 3.8+.

```bash
mvn clean package
mvn spring-boot:run
```

The service starts on `http://localhost:8080`.

Create a link:

```bash
curl -X POST http://localhost:8080/api/links \
  -H 'Content-Type: application/json' \
  -d '{"longUrl":"https://example.com"}'
```

Follow it:

```bash
curl -i http://localhost:8080/<code>
```

View stats:

```bash
curl http://localhost:8080/api/links/<code>/stats
```

Run tests:

```bash
mvn test
```

## API Reference Summary

| Method | Path | Description | Success |
|--------|------|-------------|---------|
| POST | `/api/links` | Create a short link | 201 |
| GET | `/api/links/{code}/stats` | Read link analytics | 200 |
| GET | `/{code}` | Redirect and record click | 302 |

Errors return 400 (invalid URL), 404 (unknown code), or 500, each as an `ErrorResponse`.

Full documentation: [API.md](API.md). OpenAPI source: `design/openapi.yaml`.

## Configuration

| Setting | Default | Description |
|---------|---------|-------------|
| `server.port` | `8080` | HTTP port the service listens on |
| Short code length | 7 | Fixed; base62 alphabet, generated with `SecureRandom` |
| Max URL length | 2048 | Maximum length of `longUrl` |
| Recent clicks retained | 10 | Bounded click history per link |
| Collision retry attempts | bounded | Retries when a generated code already exists |

Standard Spring Boot configuration (for example `application.properties` or environment variables such as `SERVER_PORT`) applies. No secrets are required.

## Limitations

- Storage is in-memory; data is lost on restart.
- No authentication or rate limiting.
- IP addresses are intentionally not collected.
