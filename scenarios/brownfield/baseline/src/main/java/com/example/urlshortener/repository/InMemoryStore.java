package com.example.urlshortener.repository;

import com.example.urlshortener.model.Click;
import com.example.urlshortener.model.Link;
import org.springframework.stereotype.Repository;

import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedDeque;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

@Repository
public class InMemoryStore {

    private static final int CLICK_HISTORY_MAX = 100;

    private final Map<String, Link> links = new ConcurrentHashMap<>();
    private final Map<String, Deque<Click>> clicks = new ConcurrentHashMap<>();
    private final Map<String, AtomicLong> totals = new ConcurrentHashMap<>();

    public boolean putIfAbsent(Link link) {
        return links.putIfAbsent(link.shortCode(), link) == null;
    }

    public AtomicReference<Link> find(String shortCode) {
        return new AtomicReference<>(links.get(shortCode));
    }

    public Link get(String shortCode) {
        return links.get(shortCode);
    }

    public void recordClick(Click click) {
        totals.computeIfAbsent(click.shortCode(), k -> new AtomicLong()).incrementAndGet();
        Deque<Click> deque = clicks.computeIfAbsent(click.shortCode(), k -> new ConcurrentLinkedDeque<>());
        deque.addFirst(click);
        while (deque.size() > CLICK_HISTORY_MAX) {
            deque.pollLast();
        }
    }

    public long totalClicks(String shortCode) {
        AtomicLong total = totals.get(shortCode);
        return total == null ? 0L : total.get();
    }

    public List<Click> recentClicks(String shortCode, int limit) {
        Deque<Click> deque = clicks.get(shortCode);
        if (deque == null) {
            return List.of();
        }
        return deque.stream().limit(limit).toList();
    }
}
