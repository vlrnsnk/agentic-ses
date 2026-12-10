package com.example.shortener.web;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import java.time.Instant;
import java.util.List;

public final class Dtos {
 private Dtos() {}

 @JsonIgnoreProperties(ignoreUnknown = false)
 public record CreateLinkRequest(String longUrl) {}

 public record LinkResponse(String code, String shortUrl, String longUrl, Instant createdAt) {}

 public record ClickEventDto(Instant timestamp, String userAgent) {}

 public record AnalyticsResponse(
 String code, String longUrl, long totalClicks, List<ClickEventDto> recentClicks) {}

 public record ErrorResponse(int status, String error, String message) {}
}
