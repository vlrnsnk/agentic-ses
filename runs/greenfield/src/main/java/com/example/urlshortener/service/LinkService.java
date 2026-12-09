package com.example.urlshortener.service;

import com.example.urlshortener.model.Link;
import com.example.urlshortener.repository.InMemoryStore;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.net.URI;
import java.security.SecureRandom;
import java.time.Instant;

@Service
public class LinkService {

    private static final String ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
    private static final int CODE_LENGTH = 7;
    private static final int MAX_RETRIES = 10;

    private final InMemoryStore store;
    private final String baseUrl;
    private final int maxUrlLength;
    private final SecureRandom random = new SecureRandom();

    public LinkService(InMemoryStore store,
                       @Value("${app.base-url}") String baseUrl,
                       @Value("${app.max-url-length}") int maxUrlLength) {
        this.store = store;
        this.baseUrl = baseUrl;
        this.maxUrlLength = maxUrlLength;
    }

    public Link create(String longUrl) {
        validate(longUrl);
        for (int i = 0; i < MAX_RETRIES; i++) {
            Link link = new Link(generateCode(), longUrl, Instant.now());
            if (store.putIfAbsent(link)) {
                return link;
            }
        }
        throw new IllegalStateException("Unable to generate unique short code");
    }

    public String shortUrl(String shortCode) {
        return baseUrl + "/" + shortCode;
    }

    private void validate(String longUrl) {
        if (longUrl == null || longUrl.isBlank()) {
            throw new IllegalArgumentException("longUrl is required");
        }
        if (longUrl.length() > maxUrlLength) {
            throw new IllegalArgumentException("longUrl exceeds maximum length");
        }
        try {
            URI uri = new URI(longUrl);
            String scheme = uri.getScheme();
            if (!uri.isAbsolute() || uri.getHost() == null
                    || !("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme))) {
                throw new IllegalArgumentException("longUrl must be an absolute http or https URL");
            }
        } catch (java.net.URISyntaxException e) {
            throw new IllegalArgumentException("longUrl is not a valid URI");
        }
    }

    private String generateCode() {
        StringBuilder sb = new StringBuilder(CODE_LENGTH);
        for (int i = 0; i < CODE_LENGTH; i++) {
            sb.append(ALPHABET.charAt(random.nextInt(ALPHABET.length())));
        }
        return sb.toString();
    }
}
