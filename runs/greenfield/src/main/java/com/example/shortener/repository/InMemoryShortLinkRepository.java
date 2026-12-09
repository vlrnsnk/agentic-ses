package com.example.shortener.repository;

import com.example.shortener.model.ShortLink;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.stereotype.Repository;

@Repository
public class InMemoryShortLinkRepository implements ShortLinkRepository {
 private final Map<String, ShortLink> store = new ConcurrentHashMap<>();

 @Override
 public boolean saveIfAbsent(ShortLink link) {
 return store.putIfAbsent(link.getCode(), link) == null;
 }

 @Override
 public Optional<ShortLink> findByCode(String code) {
 return Optional.ofNullable(store.get(code));
 }
}
