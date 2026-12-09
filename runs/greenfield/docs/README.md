# URL Shortener

## Project Overview

A prototype URL shortener service built with Java 17 and Spring Boot. It supports:

- Creating short links for absolute http/https URLs
- Redirecting short codes to their target URLs (302)
- Reading per-link click analytics (total clicks and the 10 most recent clicks)

Storage is in-memory and thread-safe; data does not persist across restarts.

## Quick Start

### Prerequisites

- JDK 17+
- Maven 3.8+

### Build and Test

```bash
mvn clean verify
```

### Run

```bash
mvn spring-boot:run
```

The service starts on `http://localhost:8080`.

### Try It

```bash
# Create a short link
curl -X POST http://localhost:8080/api/links \
  -H "Content-Type: application/json" \
  -d '{"longUrl":"https://example.com"}'

# Follow the redirect (replace aB3xK9z with your shortCode)
curl -i http://localhost:8080/aB3xK9z

# View analytics
curl http://localhost:8080/api/links/aB3xK9z/analytics
```

## API Reference Summary

| Method | Path | Description | Success |
|--------|------|-------------|---------|
| POST | `/api/links` | Create a short link | 201 |
| GET | `/{shortCode}` | Redirect and record click | 302 |
| GET | `/api/links/{shortCode}/analytics` | Get click analytics | 200 |

See [API.md](API.md) for full request/response details and [design/openapi.yaml](../design/openapi.yaml) for the OpenAPI specification.

## Configuration

Configuration is set via Spring Boot properties (e.g., `application.properties` or environment variables):

| Property | Description | Default |
|----------|-------------|---------|
| Base URL for `shortUrl` | Prefix used when building `shortUrl` in responses | `http://localhost:8080` |
| Retention bounds | Bounds on in-memory click history retention | See application configuration |

## Known Risks

- **No persistence:** all links and clicks are lost on restart.
- **Unbounded link growth:** the in-memory link store has no eviction policy.
- **No authentication or rate limiting:** the API is open to any client, making it susceptible to abuse.
- **Synchronous click recording:** click writes occur in the redirect request path, which can add latency under load.
- **Single instance only:** in-memory state is not shared across multiple application instances.
