package com.example.urlshortener.model;

import java.time.Instant;

public record Link(String shortCode, String longUrl, Instant createdAt) {
}
