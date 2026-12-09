package com.example.urlshortener.controller;

import com.example.urlshortener.model.Link;
import com.example.urlshortener.service.LinkService;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

@RestController
@RequestMapping("/api/links")
public class LinkController {

    private final LinkService linkService;

    public LinkController(LinkService linkService) {
        this.linkService = linkService;
    }

    @PostMapping(consumes = "application/json", produces = "application/json")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> create(@RequestBody Map<String, Object> body) {
        Object longUrl = body == null ? null : body.get("longUrl");
        if (body != null && body.size() > 1 || !(longUrl == null || longUrl instanceof String)) {
            throw new IllegalArgumentException("Invalid request body");
        }
        Link link = linkService.create((String) longUrl);
        return Map.of(
                "shortCode", link.shortCode(),
                "shortUrl", linkService.shortUrl(link.shortCode()),
                "longUrl", link.longUrl(),
                "createdAt", link.createdAt().toString());
    }
}
