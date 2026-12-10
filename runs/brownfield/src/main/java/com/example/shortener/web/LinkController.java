package com.example.shortener.web;

import com.example.shortener.model.ShortLink;
import com.example.shortener.service.InvalidRequestException;
import com.example.shortener.service.LinkService;
import com.example.shortener.web.Dtos.*;
import jakarta.servlet.http.HttpServletRequest;
import java.net.URI;
import java.util.List;
import java.util.regex.Pattern;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
public class LinkController {
 private static final Pattern CODE = Pattern.compile("^[A-Za-z0-9]{7}$");
 private final LinkService service;

 public LinkController(LinkService service) {
 this.service = service;
 }

 @PostMapping("/api/links")
 public ResponseEntity<LinkResponse> create(
 @RequestBody CreateLinkRequest req, HttpServletRequest http) {
 if (req == null) {
 throw new InvalidRequestException("Request body is required");
 }
 ShortLink link = service.create(req.longUrl());
 String base = http.getScheme() + "://" + http.getHeader(HttpHeaders.HOST);
 LinkResponse body = new LinkResponse(
 link.getCode(), base + "/" + link.getCode(), link.getLongUrl(), link.getCreatedAt());
 return ResponseEntity.status(HttpStatus.CREATED).body(body);
 }

 @GetMapping("/api/links/{code}/analytics")
 public AnalyticsResponse analytics(@PathVariable String code) {
 checkCode(code);
 ShortLink link = service.get(code);
 List<ClickEventDto> clicks = link.getRecentClicks().stream()
 .map(c -> new ClickEventDto(c.timestamp(), c.userAgent())).toList();
 return new AnalyticsResponse(
 link.getCode(), link.getLongUrl(), link.getTotalClicks(), clicks);
 }

 @GetMapping("/{code}")
 public ResponseEntity<Void> redirect(
 @PathVariable String code, @RequestHeader(value = "User-Agent", required = false) String ua) {
 checkCode(code);
 ShortLink link = service.resolveAndRecord(code, ua);
 return ResponseEntity.status(HttpStatus.FOUND)
 .location(URI.create(link.getLongUrl())).build();
 }

 private void checkCode(String code) {
 if (!CODE.matcher(code).matches()) {
 throw new InvalidRequestException("Short code must be 7 alphanumeric characters");
 }
 }
}
