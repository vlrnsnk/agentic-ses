package com.example.shortener;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@AutoConfigureMockMvc
class LinkControllerIntegrationTest {

 @Autowired
 private MockMvc mockMvc;

 @Autowired
 private ObjectMapper objectMapper;

 private JsonNode createLink(String url) throws Exception {
 MvcResult result = mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isCreated())
 .andReturn();
 return objectMapper.readTree(result.getResponse().getContentAsString());
 }

 @Test
 void createValidHttpsLink() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"https://example.com/a\"}"))
 .andExpect(status().isCreated())
 .andExpect(jsonPath("$.code").value(org.hamcrest.Matchers.matchesPattern("^[A-Za-z0-9]{7}$")))
 .andExpect(jsonPath("$.longUrl").value("https://example.com/a"))
 .andExpect(jsonPath("$.shortUrl").exists())
 .andExpect(jsonPath("$.createdAt").exists());
 }

 @Test
 void createValidHttpLink() throws Exception {
 createLink("http://example.com");
 }

 @Test
 void twoIdenticalUrlsGetDistinctCodes() throws Exception {
 JsonNode a = createLink("https://example.com/same");
 JsonNode b = createLink("https://example.com/same");
 assertNotEquals(a.get("code").asText(), b.get("code").asText());
 }

 @Test
 void createWithQueryAndFragmentPreservesUrl() throws Exception {
 JsonNode n = createLink("https://example.com/p?q=1#f");
 assertEquals("https://example.com/p?q=1#f", n.get("longUrl").asText());
 }

 @Test
 void missingLongUrlReturns400() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{}"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status").value(400))
 .andExpect(jsonPath("$.error").exists())
 .andExpect(jsonPath("$.message").exists());
 }

 @Test
 void unknownPropertyReturns400() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"https://a.com\",\"foo\":1}"))
 .andExpect(status().isBadRequest());
 }

 @ParameterizedTest
 @ValueSource(strings = {
 "ftp://example.com",
 "javascript:alert(1)",
 "/path/only",
 "http://",
 "not a url",
 "",
 "data:text/plain,hi",
 "file:///etc/passwd"
 })
 void invalidUrlsReturn400(String url) throws Exception {
 String body = objectMapper.writeValueAsString(java.util.Map.of("longUrl", url));
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content(body))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status").value(400));
 }

 @Test
 void url2049CharsReturns400() throws Exception {
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2049 - prefix.length());
 assertEquals(2049, url.length());
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isBadRequest());
 }

 @Test
 void url2048CharsReturns201() throws Exception {
 String prefix = "https://example.com/";
 String url = prefix + "a".repeat(2048 - prefix.length());
 assertEquals(2048, url.length());
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isCreated());
 }

 @Test
 void malformedJsonReturns400() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status").value(400));
 }

 @Test
 void redirectReturns302WithLocation() throws Exception {
 JsonNode link = createLink("https://example.com/target?x=1");
 String code = link.get("code").asText();
 mockMvc.perform(get("/" + code))
 .andExpect(status().isFound())
 .andExpect(header().string("Location", "https://example.com/target?x=1"));
 }

 @Test
 void redirectIncrementsClicksAndAnalyticsShowsThem() throws Exception {
 JsonNode link = createLink("https://example.com/analytics");
 String code = link.get("code").asText();

 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks").value(0))
 .andExpect(jsonPath("$.recentClicks").isEmpty())
 .andExpect(jsonPath("$.code").value(code))
 .andExpect(jsonPath("$.longUrl").value("https://example.com/analytics"));

 mockMvc.perform(get("/" + code).header("User-Agent", "Mozilla/5.0 (test)"))
 .andExpect(status().isFound());

 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks").value(1))
 .andExpect(jsonPath("$.recentClicks.length()").value(1))
 .andExpect(jsonPath("$.recentClicks[0].userAgent").value("Mozilla/5.0 (test)"))
 .andExpect(jsonPath("$.recentClicks[0].timestamp").exists());

 // reading analytics does not record a click
 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(jsonPath("$.totalClicks").value(1));
 }

 @Test
 void analyticsCapsRecentClicksAtTen() throws Exception {
 JsonNode link = createLink("https://example.com/many");
 String code = link.get("code").asText();
 for (int i = 0; i < 12; i++) {
 mockMvc.perform(get("/" + code).header("User-Agent", "ua-" + i))
 .andExpect(status().isFound());
 }
 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks").value(12))
 .andExpect(jsonPath("$.recentClicks.length()").value(10))
 .andExpect(jsonPath("$.recentClicks[0].userAgent").value("ua-11"));
 }

 @Test
 void unknownCodeRedirectReturns404() throws Exception {
 mockMvc.perform(get("/Zz9Zz9Z"))
 .andExpect(status().isNotFound())
 .andExpect(jsonPath("$.status").value(404))
 .andExpect(jsonPath("$.error").exists())
 .andExpect(jsonPath("$.message").exists());
 }

 @Test
 void unknownCodeAnalyticsReturns404() throws Exception {
 mockMvc.perform(get("/api/links/Zz9Zz9Z/analytics"))
 .andExpect(status().isNotFound())
 .andExpect(jsonPath("$.status").value(404));
 }

 @ParameterizedTest
 @ValueSource(strings = {"abcdef", "abcdefgh", "abc-123", "abc_123"})
 void malformedCodeRedirectReturns400(String code) throws Exception {
 mockMvc.perform(get("/" + code))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status").value(400));
 }

 @ParameterizedTest
 @ValueSource(strings = {"abcdef", "abcdefgh", "abc-123", "abc_123"})
 void malformedCodeAnalyticsReturns400(String code) throws Exception {
 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status").value(400));
 }

 @Test
 void redirectWithoutUserAgentStillWorks() throws Exception {
 JsonNode link = createLink("https://example.com/noua");
 String code = link.get("code").asText();
 mockMvc.perform(get("/" + code))
 .andExpect(status().isFound());
 mockMvc.perform(get("/api/links/" + code + "/analytics"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks").value(1));
 }

 @Test
 void shortUrlContainsCode() throws Exception {
 JsonNode link = createLink("https://example.com/short");
 assertTrue(link.get("shortUrl").asText().endsWith("/" + link.get("code").asText()));
 }
}
