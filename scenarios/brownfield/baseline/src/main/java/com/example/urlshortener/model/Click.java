package com.example.urlshortener.model;

import java.time.Instant;

public record Click(String shortCode, Instant timestamp, String userAgent) {
}
