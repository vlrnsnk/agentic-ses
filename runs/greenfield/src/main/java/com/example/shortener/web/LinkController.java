package com.example.shortener.web;

import com.example.shortener.model.ShortLink;
import com.example.shortener.service.LinkService;
import com.example.shortener.web.Dtos.CreateLinkRequest;
import com.example.shortener.web.Dtos.LinkResponse;
import com.example.shortener.web.Dtos.LinkStatsResponse;
import jakarta.servlet.http.HttpServletRequest;
import java.net.URI;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class LinkController {
 private final LinkService service;

 public LinkController(LinkService service) {
 this.service = service;
 }

 @PostMapping("/api/links")
 public ResponseEntity<LinkResponse> create(@RequestBody CreateLinkRequest req,
 HttpServletRequest http) {
 ShortLink link = service.create(req == null ? null : req.longUrl());
 String base = http.getScheme() + "://" + http.getServerName() + ":" + http.getServerPort();
 LinkResponse body = new LinkResponse(link.getCode(), base + "/" + link.getCode(),
 link.getLongUrl(), link.getCreatedAt());
 return ResponseEntity.status(HttpStatus.CREATED).body(body);
 }

 @GetMapping("/api/links/{code}/stats")
 public LinkStatsResponse stats(@PathVariable String code) {
 ShortLink link = service.get(code);
 return new LinkStatsResponse(link.getCode(), link.getLongUrl(),
 link.getTotalClicks(), link.getRecentClicks());
 }

 @GetMapping("/{code:[A-Za-z0-9]{7}}")
 public ResponseEntity<Void> redirect(@PathVariable String code, HttpServletRequest http) {
 ShortLink link = service.redirect(code, http.getHeader(HttpHeaders.USER_AGENT));
 return ResponseEntity.status(HttpStatus.FOUND)
 .location(URI.create(link.getLongUrl())).build();
 }
}
