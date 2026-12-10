package com.example.shortener.service;

import com.example.shortener.model.ClickEvent;
import com.example.shortener.model.ShortLink;
import com.example.shortener.repository.ShortLinkRepository;
import java.net.URI;
import java.security.SecureRandom;
import java.time.Instant;
import org.springframework.stereotype.Service;

@Service
public class LinkService {
 private static final String ALPHABET =
 "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
 private static final int MAX_ATTEMPTS = 10;
 private final SecureRandom random = new SecureRandom();
 private final ShortLinkRepository repository;

 public LinkService(ShortLinkRepository repository) {
 this.repository = repository;
 }

 public ShortLink create(String longUrl) {
 validateUrl(longUrl);
 for (int i = 0; i < MAX_ATTEMPTS; i++) {
 ShortLink link = new ShortLink(generateCode(), longUrl, Instant.now());
 if (repository.saveIfAbsent(link)) {
 return link;
 }
 }
 throw new IllegalStateException("Could not generate unique code");
 }

 public ShortLink get(String code) {
 return repository.findByCode(code).orElseThrow(() -> new LinkNotFoundException(code));
 }

 public ShortLink redirect(String code, String userAgent) {
 ShortLink link = get(code);
 link.addClick(new ClickEvent(Instant.now(), userAgent));
 return link;
 }

 String generateCode() {
 StringBuilder sb = new StringBuilder(7);
 for (int i = 0; i < 7; i++) {
 sb.append(ALPHABET.charAt(random.nextInt(ALPHABET.length())));
 }
 return sb.toString();
 }

 static void validateUrl(String url) {
 if (url == null || url.isBlank() || url.length() > 2048) {
 throw new InvalidUrlException("longUrl must be 1-2048 characters");
 }
 try {
 URI uri = new URI(url);
 String scheme = uri.getScheme();
 boolean ok = scheme != null
 && (scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))
 && uri.getHost() != null;
 if (!ok) {
 throw new InvalidUrlException("longUrl must be an absolute http/https URL");
 }
 } catch (java.net.URISyntaxException e) {
 throw new InvalidUrlException("longUrl is malformed");
 }
 }
}
