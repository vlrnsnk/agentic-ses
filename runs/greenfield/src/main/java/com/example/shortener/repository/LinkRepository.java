package com.example.shortener.repository;

import com.example.shortener.model.Click;
import com.example.shortener.model.ShortLink;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.stereotype.Repository;

@Repository
public class LinkRepository {
 private static final int WINDOW = 10;

 private static class Stats {
 final AtomicLong total = new AtomicLong();
 final Deque<Click> recent = new ArrayDeque<>();
 }

 private final Map<String, ShortLink> links = new ConcurrentHashMap<>();
 private final Map<String, Stats> stats = new ConcurrentHashMap<>();

 public boolean saveIfAbsent(ShortLink link) {
 if (links.putIfAbsent(link.code(), link) == null) {
 stats.put(link.code(), new Stats());
 return true;
 }
 return false;
 }

 public Optional<ShortLink> find(String code) {
 return Optional.ofNullable(links.get(code));
 }

 public void recordClick(String code, Click click) {
 Stats s = stats.get(code);
 if (s == null) {
 return;
 }
 synchronized (s) {
 s.total.incrementAndGet();
 s.recent.addFirst(click);
 while (s.recent.size() > WINDOW) {
 s.recent.removeLast();
 }
 }
 }

 public long totalClicks(String code) {
 Stats s = stats.get(code);
 return s == null ? 0 : s.total.get();
 }

 public List<Click> recentClicks(String code) {
 Stats s = stats.get(code);
 if (s == null) {
 return List.of();
 }
 synchronized (s) {
 return new ArrayList<>(s.recent);
 }
 }
}
