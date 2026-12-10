package com.example.shortener.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.example.shortener.model.ShortLink;
import com.example.shortener.repository.InMemoryShortLinkRepository;
import com.example.shortener.repository.ShortLinkRepository;
import java.time.Instant;
import java.util.Optional;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;

class LinkServiceTest {

 private ShortLinkRepository repository;
 private LinkService service;

 @BeforeEach
 void setUp() {
 repository = mock(ShortLinkRepository.class);
 service = new LinkService(repository);
 }

 @Test
 void createStoresLinkWithSevenCharAlphanumericCode() {
 when(repository.saveIfAbsent(any(ShortLink.class))).thenReturn(true);

 ShortLink link = service.create("https://example.com/x");

 assertNotNull(link);
 assertTrue(link.getCode().matches("^[A-Za-z0-9]{7}$"));
 assertEquals("https://example.com/x", link.getLongUrl());
 assertNotNull(link.getCreatedAt());
 verify(repository, times(1)).saveIfAbsent(any(ShortLink.class));
 }

 @Test
 void createRetriesOnCodeCollision() {
 when(repository.saveIfAbsent(any(ShortLink.class)))
 .thenReturn(false)
 .thenReturn(false)
 .thenReturn(true);

 ShortLink link = service.create("http://example.com");

 assertNotNull(link);
 ArgumentCaptor<ShortLink> captor = ArgumentCaptor.forClass(ShortLink.class);
 verify(repository, times(3)).saveIfAbsent(captor.capture());
 assertEquals(link.getCode(), captor.getAllValues().get(2).getCode());
 }

 @ParameterizedTest
 @NullSource
 @ValueSource(strings = {
 "",
 " ",
 "ftp://example.com",
 "javascript:alert(1)",
 "/relative/path",
 "http://",
 "not a url",
 "file:///etc/passwd",
 "data:text/plain,hi"
 })
 void createWithInvalidUrlThrowsAndStoresNothing(String url) {
 assertThrows(InvalidRequestException.class, () -> service.create(url));
 verify(repository, never()).saveIfAbsent(any());
 }

 @Test
 void createRejectsUrlLongerThan2048() {
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2049 - prefix.length());
 assertThrows(InvalidRequestException.class, () -> service.create(url));
 verify(repository, never()).saveIfAbsent(any());
 }

 @Test
 void createAcceptsUrlOfExactly2048() {
 when(repository.saveIfAbsent(any(ShortLink.class))).thenReturn(true);
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2048 - prefix.length());
 ShortLink link = service.create(url);
 assertEquals(url, link.getLongUrl());
 }

 @Test
 void resolveAndRecordRecordsClick() {
 ShortLink existing = new ShortLink("abcDEF1", "https://example.com", Instant.now());
 when(repository.findByCode("abcDEF1")).thenReturn(Optional.of(existing));

 ShortLink result = service.resolveAndRecord("abcDEF1", "JUnit-UA");

 assertEquals("https://example.com", result.getLongUrl());
 assertEquals(1, result.getTotalClicks());
 assertEquals(1, result.getRecentClicks().size());
 assertEquals("JUnit-UA", result.getRecentClicks().get(0).userAgent());
 assertNotNull(result.getRecentClicks().get(0).timestamp());
 }

 @Test
 void resolveAndRecordWithNullUserAgent() {
 ShortLink existing = new ShortLink("abcDEF1", "https://example.com", Instant.now());
 when(repository.findByCode("abcDEF1")).thenReturn(Optional.of(existing));

 service.resolveAndRecord("abcDEF1", null);

 assertEquals(1, existing.getTotalClicks());
 assertEquals(null, existing.getRecentClicks().get(0).userAgent());
 }

 @Test
 void resolveUnknownCodeThrowsNotFound() {
 when(repository.findByCode("nope123")).thenReturn(Optional.empty());
 assertThrows(NotFoundException.class, () -> service.resolveAndRecord("nope123", "ua"));
 }

 @Test
 void getUnknownCodeThrowsNotFound() {
 when(repository.findByCode("nope123")).thenReturn(Optional.empty());
 assertThrows(NotFoundException.class, () -> service.get("nope123"));
 }

 @Test
 void getDoesNotRecordClick() {
 ShortLink existing = new ShortLink("abcDEF1", "https://example.com", Instant.now());
 when(repository.findByCode("abcDEF1")).thenReturn(Optional.of(existing));

 service.get("abcDEF1");
 service.get("abcDEF1");

 assertEquals(0, existing.getTotalClicks());
 assertTrue(existing.getRecentClicks().isEmpty());
 }

 @Test
 void recentClicksBoundedToTenMostRecentFirst() {
 ShortLink existing = new ShortLink("abcDEF1", "https://example.com", Instant.now());
 when(repository.findByCode("abcDEF1")).thenReturn(Optional.of(existing));

 for (int i = 0; i < 15; i++) {
 service.resolveAndRecord("abcDEF1", "ua-" + i);
 }

 assertEquals(15, existing.getTotalClicks());
 assertEquals(10, existing.getRecentClicks().size());
 assertEquals("ua-14", existing.getRecentClicks().get(0).userAgent());
 assertEquals("ua-5", existing.getRecentClicks().get(9).userAgent());
 }

 @Test
 void concurrentRedirectsProduceExactTotal() throws Exception {
 InMemoryShortLinkRepository realRepo = new InMemoryShortLinkRepository();
 LinkService realService = new LinkService(realRepo);
 ShortLink link = realService.create("https://example.com/concurrent");
 String code = link.getCode();

 int threads = 20;
 int perThread = 100;
 ExecutorService pool = Executors.newFixedThreadPool(threads);
 CountDownLatch ready = new CountDownLatch(threads);
 CountDownLatch start = new CountDownLatch(1);
 CountDownLatch done = new CountDownLatch(threads);

 for (int t = 0; t < threads; t++) {
 pool.submit(() -> {
 ready.countDown();
 try {
 start.await();
 for (int i = 0; i < perThread; i++) {
 realService.resolveAndRecord(code, "ua");
 }
 } catch (InterruptedException e) {
 Thread.currentThread().interrupt();
 } finally {
 done.countDown();
 }
 });
 }
 ready.await();
 start.countDown();
 assertTrue(done.await(30, TimeUnit.SECONDS));
 pool.shutdown();

 assertEquals((long) threads * perThread, realService.get(code).getTotalClicks());
 assertTrue(realService.get(code).getRecentClicks().size() <= 10);
 }

 @Test
 void createWithRealRepositoryProducesUniqueCodes() {
 LinkService realService = new LinkService(new InMemoryShortLinkRepository());
 java.util.Set<String> codes = new java.util.HashSet<>();
 for (int i = 0; i < 500; i++) {
 codes.add(realService.create("https://example.com/" + i).getCode());
 }
 assertEquals(500, codes.size());
 }
}
