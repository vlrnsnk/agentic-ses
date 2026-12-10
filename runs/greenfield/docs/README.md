# URL Shortener Prototype

## Overview

A lightweight URL shortener built with Java 17 and Spring Boot. It creates short codes for absolute http/https URLs, redirects visitors to the original URL while counting clicks, and exposes per-link analytics.

This is a prototype: storage is in-memory, there is no authentication, and there is no retention policy.

## Quick Start

Prerequisites: Java 17+, Maven 3.8+.

```bash
# Build and run tests
mvn clean verify

# Start the application
mvn spring-boot:run
```

The service listens on `http://localhost:8080` by default.

Create a short link:

```bash
curl -X POST http://localhost:8080/api/links \
  -H 'Content-Type: application/json' \
  -d '{"longUrl": "https://example.com"}'
```

Follow the short link:

```bash
curl -i http://localhost:8080/<code>
```

View analytics:

```bash
curl http://localhost:8080/api/links/<code>/analytics
```

## API Reference Summary

| Method | Path                         | Description                              | Success |
|--------|------------------------------|------------------------------------------|---------|
| POST   | /api/links                   | Create a short link                      | 201     |
| GET    | /{code}                      | Redirect to original URL, record click   | 302     |
| GET    | /api/links/{code}/analytics  | Total clicks and last 10 clicks          | 200     |

Errors: `400` (malformed input or code) and `404` (unknown code), both returned as `ErrorResponse` JSON.

Full documentation: [API.md](API.md). OpenAPI specification: `design/openapi.yaml`.

## Configuration

Configuration is set in `src/main/resources/application.properties`.

| Property         | Default   | Description                          |
|------------------|-----------|--------------------------------------|
| server.port      | 8080      | HTTP port the service listens on     |

Behavior constants:

- Short code length: 7 characters, alphabet `[A-Za-z0-9]`, generated with `SecureRandom`.
- Maximum long URL length: 2048 characters.
- Recent click window: last 10 clicks.

Privacy: client IP addresses are not logged or persisted.

## Prototype Limitations

- In-memory storage; all links and clicks are lost on restart.
- No authentication or authorization.
- No data retention policy.
- No rate limiting.
