package com.example.shortener;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.example.shortener.model.ShortLink;
import com.example.shortener.repository.ShortLinkRepository;
import com.example.shortener.service.InvalidUrlException;
import com.example.shortener.service.LinkNotFoundException;
import com.example.shortener.service.LinkService;
import java.util.Optional;
import java.util.regex.Pattern;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullAndEmptySource;
import org.junit.jupiter.params.provider.ValueSource;

class LinkServiceTest {

 private ShortLinkRepository repository;
 private LinkService service;

 @BeforeEach
 void setUp() {
 repository = mock(ShortLinkRepository.class);
 service = new LinkService(repository);
 }

 @Test
 void create_succeedsOnFirstAttempt() {
 when(repository.saveIfAbsent(any(ShortLink.class))).thenReturn(true);
 ShortLink link = service.create("https://example.com/x");
 assertNotNull(link);
 assertEquals("https://example.com/x", link.getLongUrl());
 assertTrue(Pattern.matches("^[A-Za-z0-9]{7}$", link.getCode()));
 assertNotNull(link.getCreatedAt());
 verify(repository, times(1)).saveIfAbsent(any(ShortLink.class));
 }

 @Test
 void create_retriesOnCollision() {
 when(repository.saveIfAbsent(any(ShortLink.class)))
 .thenReturn(false)
 .thenReturn(false)
 .thenReturn(true);
 ShortLink link = service.create("https://example.com/x");
 assertNotNull(link);
 verify(repository, times(3)).saveIfAbsent(any(ShortLink.class));
 }

 @Test
 void create_throwsAfterMaxAttempts() {
 when(repository.saveIfAbsent(any(ShortLink.class))).thenReturn(false);
 assertThrows(IllegalStateException.class, () -> service.create("https://example.com/x"));
 verify(repository, times(10)).saveIfAbsent(any(ShortLink.class));
 }

 @ParameterizedTest
 @NullAndEmptySource
 @ValueSource(strings = {" ", "ftp://example.com", "javascript:alert(1)", "//host/path",
 "/relative", "https://", "http://exa mple.com"})
 void create_invalidUrl_throws(String url) {
 assertThrows(InvalidUrlException.class, () -> service.create(url));
 }

 @Test
 void create_urlOfExactly2048Chars_isAccepted() {
 when(repository.saveIfAbsent(any(ShortLink.class))).thenReturn(true);
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2048 - prefix.length());
 assertEquals(2048, url.length());
 ShortLink link = service.create(url);
 assertEquals(url, link.getLongUrl());
 }

 @Test
 void create_urlOf2049Chars_isRejected() {
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2049 - prefix.length());
 assertEquals(2049, url.length());
 assertThrows(InvalidUrlException.class, () -> service.create(url));
 }

 @Test
 void get_unknownCode_throwsNotFound() {
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.empty());
 assertThrows(LinkNotFoundException.class, () -> service.get("ABCDEFG"));
 }

 @Test
 void get_knownCode_returnsLink() {
 ShortLink existing = new ShortLink("ABCDEFG", "https://example.com", java.time.Instant.now());
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.of(existing));
 assertEquals(existing, service.get("ABCDEFG"));
 }

 @Test
 void redirect_recordsClickWithUserAgent() {
 ShortLink existing = new ShortLink("ABCDEFG", "https://example.com", java.time.Instant.now());
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.of(existing));
 ShortLink result = service.redirect("ABCDEFG", "agent");
 assertEquals(1, result.getTotalClicks());
 assertEquals(1, result.getRecentClicks().size());
 assertEquals("agent", result.getRecentClicks().get(0).userAgent());
 }

 @Test
 void redirect_nullUserAgent_isRecordedAsNull() {
 ShortLink existing = new ShortLink("ABCDEFG", "https://example.com", java.time.Instant.now());
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.of(existing));
 service.redirect("ABCDEFG", null);
 assertEquals(null, existing.getRecentClicks().get(0).userAgent());
 }

 @Test
 void redirect_unknownCode_throwsAndDoesNotRecord() {
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.empty());
 assertThrows(LinkNotFoundException.class, () -> service.redirect("ABCDEFG", "ua"));
 }

 @Test
 void redirect_keepsOnlyTenMostRecentClicksNewestFirst() {
 ShortLink existing = new ShortLink("ABCDEFG", "https://example.com", java.time.Instant.now());
 when(repository.findByCode("ABCDEFG")).thenReturn(Optional.of(existing));
 for (int i = 0; i < 25; i++) {
 service.redirect("ABCDEFG", "ua-" + i);
 }
 assertEquals(25, existing.getTotalClicks());
 assertEquals(10, existing.getRecentClicks().size());
 assertEquals("ua-24", existing.getRecentClicks().get(0).userAgent());
 assertEquals("ua-15", existing.getRecentClicks().get(9).userAgent());
 }
}
