# Data Model

## Entities

### Link (in-memory)
| Field | Type | Constraints | Description |
|-----------|----------------|--------------------------------|------------------------------------|
| shortCode | String | Unique, non-null | Generated identifier for the link |
| targetUrl | String | Non-null, valid absolute URL | Destination URL as submitted |
| createdAt | Instant | Non-null, set on creation | Creation timestamp |

Storage: `ConcurrentHashMap<String, Link>` keyed by `shortCode`. No persistence across restarts.

### BlockedDomains (configuration, not persisted)
| Field | Type | Constraints | Description |
|---------|-----------------|--------------------------------|-------------------------------------------------|
| domains | Set<String> | Lowercased, trimmed, non-empty | Parsed from `app.blocked-domains` at startup |

Source: property `app.blocked-domains` (comma-separated, default empty). Bound via `@ConfigurationProperties` or `@Value`.

## Relationships
- Link has no relationships to other entities.
- BlockedDomains is consulted by the link creation service; it is not related to Link records and does not affect stored links.

## Matching Rules
- Extract host from `targetUrl` using `java.net.URI#getHost()`; lowercase it.
- A target is blocked if host equals a blocked domain or ends with `"." + blockedDomain`.
- If host cannot be determined (null), treat the input as malformed (400 via existing validation).
