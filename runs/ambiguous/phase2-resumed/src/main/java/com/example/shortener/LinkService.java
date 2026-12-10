package com.example.shortener;

import java.net.URI;
import java.time.Instant;
import java.util.UUID;
import org.springframework.stereotype.Service;

@Service
public class LinkService {
 private final LinkRepository repository;
 private final DomainBlocklistService blocklist;

 public LinkService(LinkRepository repository, DomainBlocklistService blocklist) {
 this.repository = repository;
 this.blocklist = blocklist;
 }

 public Link create(String targetUrl) {
 if (targetUrl == null || targetUrl.isBlank() || targetUrl.length() > 2048) {
 throw new InvalidLinkException("Invalid target URL");
 }
 URI uri;
 try {
 uri = new URI(targetUrl.trim());
 } catch (Exception e) {
 throw new InvalidLinkException("Invalid target URL");
 }
 String scheme = uri.getScheme();
 if (scheme == null || uri.getHost() == null
 || !(scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))) {
 throw new InvalidLinkException("Invalid target URL");
 }
 if (blocklist.isBlocked(uri)) {
 throw new InvalidLinkException("Target URL domain is blocked");
 }
 String code;
 do {
 code = UUID.randomUUID().toString().replace("-", "").substring(0, 8);
 } while (repository.exists(code));
 return repository.save(new Link(code, targetUrl.trim(), Instant.now()));
 }

 public Link get(String shortCode) {
 return repository.findByShortCode(shortCode)
 .orElseThrow(() -> new LinkNotFoundException("Short link not found"));
 }
}
