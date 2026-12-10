package com.example.shortener;

import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.stereotype.Repository;

@Repository
public class LinkRepository {
 private final Map<String, Link> store = new ConcurrentHashMap<>();

 public Link save(Link link) {
 store.put(link.shortCode(), link);
 return link;
 }

 public Optional<Link> findByShortCode(String shortCode) {
 return Optional.ofNullable(store.get(shortCode));
 }

 public boolean exists(String shortCode) {
 return store.containsKey(shortCode);
 }
}
