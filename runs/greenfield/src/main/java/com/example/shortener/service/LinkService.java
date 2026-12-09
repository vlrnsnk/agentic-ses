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
 private static final int CODE_LENGTH = 7;
 private final SecureRandom random = new SecureRandom();
 private final ShortLinkRepository repository;

 public LinkService(ShortLinkRepository repository) {
 this.repository = repository;
 }

 public ShortLink create(String longUrl) {
 validateUrl(longUrl);
 while (true) {
 ShortLink link = new ShortLink(generateCode(), longUrl, Instant.now());
 if (repository.saveIfAbsent(link)) {
 return link;
 }
 }
 }

 public ShortLink resolveAndRecord(String code, String userAgent) {
 ShortLink link = get(code);
 link.recordClick(new ClickEvent(Instant.now(), userAgent));
 return link;
 }

 public ShortLink get(String code) {
 return repository.findByCode(code)
 .orElseThrow(() -> new NotFoundException("Unknown short code: " + code));
 }

 private String generateCode() {
 StringBuilder sb = new StringBuilder(CODE_LENGTH);
 for (int i = 0; i < CODE_LENGTH; i++) {
 sb.append(ALPHABET.charAt(random.nextInt(ALPHABET.length())));
 }
 return sb.toString();
 }

 private void validateUrl(String url) {
 if (url == null || url.isBlank() || url.length() > 2048) {
 throw new InvalidRequestException("longUrl must be 1-2048 characters");
 }
 try {
 URI uri = new URI(url);
 String scheme = uri.getScheme();
 boolean okScheme = "http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme);
 if (!uri.isAbsolute() || !okScheme || uri.getHost() == null) {
 throw new InvalidRequestException("longUrl must be an absolute http or https URL");
 }
 } catch (java.net.URISyntaxException e) {
 throw new InvalidRequestException("longUrl is malformed");
 }
 }
}
