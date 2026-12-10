package com.example.shortener.service;

import com.example.shortener.exception.BadRequestException;
import com.example.shortener.exception.NotFoundException;
import com.example.shortener.model.Click;
import com.example.shortener.model.LinkAnalytics;
import com.example.shortener.model.ShortLink;
import com.example.shortener.repository.LinkRepository;
import java.net.URI;
import java.security.SecureRandom;
import java.time.Instant;
import org.springframework.stereotype.Service;

@Service
public class LinkService {
 private static final String ALPHABET =
 "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
 private final SecureRandom random = new SecureRandom();
 private final LinkRepository repository;

 public LinkService(LinkRepository repository) {
 this.repository = repository;
 }

 public ShortLink create(String longUrl, String baseUrl) {
 validate(longUrl);
 while (true) {
 String code = generateCode();
 ShortLink link = new ShortLink(code, longUrl, baseUrl + "/" + code, Instant.now());
 if (repository.saveIfAbsent(link)) {
 return link;
 }
 }
 }

 public String resolveAndRecord(String code, String userAgent) {
 ShortLink link = repository.find(code)
 .orElseThrow(() -> new NotFoundException("Unknown short code: " + code));
 repository.recordClick(code, new Click(Instant.now(), userAgent));
 return link.longUrl();
 }

 public LinkAnalytics analytics(String code) {
 repository.find(code)
 .orElseThrow(() -> new NotFoundException("Unknown short code: " + code));
 return new LinkAnalytics(code, repository.totalClicks(code), repository.recentClicks(code));
 }

 private String generateCode() {
 StringBuilder sb = new StringBuilder(7);
 for (int i = 0; i < 7; i++) {
 sb.append(ALPHABET.charAt(random.nextInt(ALPHABET.length())));
 }
 return sb.toString();
 }

 private void validate(String longUrl) {
 if (longUrl == null || longUrl.isBlank()) {
 throw new BadRequestException("longUrl is required");
 }
 try {
 URI uri = new URI(longUrl);
 String scheme = uri.getScheme();
 boolean ok = scheme != null
 && (scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))
 && uri.getHost() != null;
 if (!ok) {
 throw new BadRequestException("longUrl must be an absolute http or https URL");
 }
 } catch (java.net.URISyntaxException e) {
 throw new BadRequestException("longUrl is not a valid URL");
 }
 }
}
