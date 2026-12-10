package com.example.shortener;

import java.net.URI;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

@Service
public class DomainBlocklistService {
 private final List<String> blocked;

 public DomainBlocklistService(@Value("${app.blocked-domains:}") String config) {
 this.blocked = Arrays.stream(config.split(","))
 .map(s -> s.trim().toLowerCase(Locale.ROOT))
 .filter(s -> !s.isEmpty())
 .toList();
 }

 public boolean isBlocked(URI uri) {
 String host = uri.getHost();
 if (host == null) {
 return false;
 }
 String h = host.toLowerCase(Locale.ROOT);
 for (String d : blocked) {
 if (h.equals(d) || h.endsWith("." + d)) {
 return true;
 }
 }
 return false;
 }
}
