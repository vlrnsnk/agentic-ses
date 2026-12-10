package com.example.shortener;

import java.net.URI;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
public class LinkController {
 private final LinkService service;

 public LinkController(LinkService service) {
 this.service = service;
 }

 @PostMapping("/api/links")
 public ResponseEntity<Link> create(@RequestBody CreateLinkRequest request) {
 Link link = service.create(request == null ? null : request.targetUrl());
 return ResponseEntity.status(HttpStatus.CREATED).body(link);
 }

 @GetMapping("/{shortCode}")
 public ResponseEntity<Void> redirect(@PathVariable String shortCode) {
 Link link = service.get(shortCode);
 return ResponseEntity.status(HttpStatus.FOUND)
 .header(HttpHeaders.LOCATION, URI.create(link.targetUrl()).toString())
 .build();
 }
}
