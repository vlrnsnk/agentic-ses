package com.example.shortener.model;

import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.concurrent.atomic.AtomicLong;

public class ShortLink {
 private static final int MAX_RECENT = 10;
 private final String code;
 private final String longUrl;
 private final Instant createdAt;
 private final AtomicLong totalClicks = new AtomicLong();
 private final Deque<ClickEvent> recent = new ArrayDeque<>();

 public ShortLink(String code, String longUrl, Instant createdAt) {
 this.code = code;
 this.longUrl = longUrl;
 this.createdAt = createdAt;
 }

 public String getCode() { return code; }
 public String getLongUrl() { return longUrl; }
 public Instant getCreatedAt() { return createdAt; }
 public long getTotalClicks() { return totalClicks.get(); }

 public void recordClick(ClickEvent event) {
 totalClicks.incrementAndGet();
 synchronized (recent) {
 recent.addFirst(event);
 while (recent.size() > MAX_RECENT) {
 recent.removeLast();
 }
 }
 }

 public List<ClickEvent> getRecentClicks() {
 synchronized (recent) {
 return new ArrayList<>(recent);
 }
 }
}
