package com.example.shortener.controller;

import com.example.shortener.exception.BadRequestException;
import com.example.shortener.exception.NotFoundException;
import com.example.shortener.model.CreateLinkRequest;
import com.example.shortener.model.ErrorResponse;
import com.example.shortener.model.LinkAnalytics;
import com.example.shortener.model.ShortLink;
import com.example.shortener.service.LinkService;
import jakarta.servlet.http.HttpServletRequest;
import java.net.URI;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.*;

@RestController
public class LinkController {
 private final LinkService service;

 public LinkController(LinkService service) {
 this.service = service;
 }

 @PostMapping("/api/links")
 public ResponseEntity<ShortLink> create(@RequestBody CreateLinkRequest req,
 HttpServletRequest http) {
 String base = http.getScheme() + "://" + http.getServerName()
 + (http.getServerPort() == 80 || http.getServerPort() == 443
 ? "" : ":" + http.getServerPort());
 ShortLink link = service.create(req.longUrl(), base);
 return ResponseEntity.status(HttpStatus.CREATED).body(link);
 }

 @GetMapping("/{code:[A-Za-z0-9]{7}}")
 public ResponseEntity<Void> redirect(@PathVariable String code,
 @RequestHeader(value = HttpHeaders.USER_AGENT, required = false) String ua) {
 String target = service.resolveAndRecord(code, ua);
 return ResponseEntity.status(HttpStatus.FOUND).location(URI.create(target)).build();
 }

 @GetMapping("/api/links/{code}/analytics")
 public LinkAnalytics analytics(@PathVariable String code) {
 return service.analytics(code);
 }

 @ExceptionHandler({BadRequestException.class, HttpMessageNotReadableException.class})
 public ResponseEntity<ErrorResponse> badRequest(Exception e) {
 return ResponseEntity.badRequest().body(new ErrorResponse(400, e.getMessage()));
 }

 @ExceptionHandler(NotFoundException.class)
 public ResponseEntity<ErrorResponse> notFound(NotFoundException e) {
 return ResponseEntity.status(404).body(new ErrorResponse(404, e.getMessage()));
 }

 @ExceptionHandler(Exception.class)
 public ResponseEntity<ErrorResponse> error(Exception e) {
 return ResponseEntity.status(500).body(new ErrorResponse(500, "Internal server error"));
 }
}
