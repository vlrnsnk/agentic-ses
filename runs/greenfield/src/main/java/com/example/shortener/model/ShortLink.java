package com.example.shortener.model;

import java.time.Instant;

public record ShortLink(String code, String longUrl, String shortUrl, Instant createdAt) {
}
