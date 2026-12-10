package com.example.shortener;

import java.time.Instant;

public record Link(String shortCode, String targetUrl, Instant createdAt) {
}
