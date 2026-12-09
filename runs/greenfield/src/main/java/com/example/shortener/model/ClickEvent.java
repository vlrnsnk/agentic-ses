package com.example.shortener.model;

import java.time.Instant;

public record ClickEvent(Instant timestamp, String userAgent) {
}
