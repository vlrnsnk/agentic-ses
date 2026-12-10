package com.example.shortener.web;

import com.example.shortener.model.ClickEvent;
import java.time.Instant;
import java.util.List;

public final class Dtos {
 private Dtos() {}

 public record CreateLinkRequest(String longUrl) {}

 public record LinkResponse(String code, String shortUrl, String longUrl, Instant createdAt) {}

 public record LinkStatsResponse(String code, String longUrl, long totalClicks,
 List<ClickEvent> recentClicks) {}

 public record ErrorResponse(int status, String error, String message, Instant timestamp) {}
}
