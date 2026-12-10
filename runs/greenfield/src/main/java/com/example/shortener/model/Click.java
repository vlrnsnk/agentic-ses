package com.example.shortener.model;

import java.time.Instant;

public record Click(Instant timestamp, String userAgent) {
}
