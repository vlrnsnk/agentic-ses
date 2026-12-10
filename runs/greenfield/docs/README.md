# URL Shortener

## Project Overview

A public, unauthenticated URL shortener prototype built with Java 17 and Spring Boot. It generates 7-character case-sensitive alphanumeric codes for long URLs, redirects visitors with HTTP 302, and records basic click analytics (timestamp and User-Agent only).

**Important:** This is a prototype. All data is stored in memory and is lost on restart.

## Quick Start

### Prerequisites

- Java 17+
- Maven 3.8+

### Build and Run

```bash
mvn clean package
mvn spring-boot:run
```

The service starts on `http://localhost:8080`.

### Try It Out

```bash
# Create a short link
curl -X POST http://localhost:8080/api/links \
 -H 'Content-Type: application/json' \
 -d '{"longUrl": "https://example.com"}'

# Follow the redirect (replace CODE with the returned code)
curl -i http://localhost:8080/CODE

# View analytics
curl http://localhost:8080/api/links/CODE/analytics
```

## API Reference Summary

| Method | Path | Description | Success | Errors |
|--------|------|-------------|---------|--------|
| POST | `/api/links` | Create a short link | 201 | 400 |
| GET | `/{code}` | Redirect to long URL | 302 | 404 |
| GET | `/api/links/{code}/analytics` | Get click analytics | 200 | 404 |

See [API.md](API.md) for full request/response details and examples.

## Configuration

| Setting | Default | Description |
|---------|---------|-------------|
| Server port | `8080` | Standard Spring Boot `server.port` property |
| Short code length | 7 | Fixed in code; not configurable |
| Short code alphabet | `A-Za-z0-9` (62 chars) | Fixed in code |
| Recent clicks window | 10 | Fixed in code |
| Storage | In-memory (`ConcurrentHashMap`) | No external database |

Override the port with:

```bash
mvn spring-boot:run -Dspring-boot.run.arguments=--server.port=9090
```

## Known Limitations and Risks

- **No persistence:** All links and analytics are lost on restart.
- **Unbounded memory growth:** Links and per-link stats accumulate without eviction, so memory use grows with usage.
- **No authentication or rate limiting:** Anyone can create links and read analytics, making the service open to abuse (spam links, resource exhaustion).
- **No deduplication:** Each create request generates a new code, even for the same long URL.
- **Short code collisions:** Handled by retry, but collision probability rises as the number of codes grows.
- **Privacy:** Only timestamps and User-Agent strings are stored; IP addresses are intentionally not recorded. User-Agent values may still be considered personal data in some jurisdictions.
- **Open redirect risk:** Any valid http/https URL can be shortened and redirected to, which may be abused for phishing.

## Documentation

- [API Reference](API.md)
