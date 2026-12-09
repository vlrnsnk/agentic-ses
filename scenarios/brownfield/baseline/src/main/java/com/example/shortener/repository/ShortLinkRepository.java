package com.example.shortener.repository;

import com.example.shortener.model.ShortLink;
import java.util.Optional;

public interface ShortLinkRepository {
 boolean saveIfAbsent(ShortLink link);

 Optional<ShortLink> findByCode(String code);
}
