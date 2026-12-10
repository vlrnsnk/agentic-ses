package com.example.shortener;

import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.is;
import static org.hamcrest.Matchers.matchesPattern;
import static org.hamcrest.Matchers.nullValue;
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

 private String createLink(String url) throws Exception {
 MvcResult result = mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isCreated())
 .andReturn();
 JsonNode node = objectMapper.readTree(result.getResponse().getContentAsString());
 return node.get("code").asText();
 }

 @Test
 void createLink_validHttps_returns201() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"https://example.com/a\"}"))
 .andExpect(status().isCreated())
 .andExpect(jsonPath("$.code", matchesPattern("^[A-Za-z0-9]{7}$")))
 .andExpect(jsonPath("$.longUrl", is("https://example.com/a")))
 .andExpect(jsonPath("$.shortUrl").exists())
 .andExpect(jsonPath("$.createdAt").exists());
 }

 @Test
 void createLink_validHttp_returns201() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"http://example.com\"}"))
 .andExpect(status().isCreated());
 }

 @Test
 void createLink_sameUrlTwice_distinctCodes() throws Exception {
 String c1 = createLink("https://example.com/dup");
 String c2 = createLink("https://example.com/dup");
 org.junit.jupiter.api.Assertions.assertNotEquals(c1, c2);
 }

 @Test
 void createLink_tooLongUrl_returns400() throws Exception {
 String url = "https://example.com/" + "a".repeat(2049);
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status", is(400)));
 }

 @ParameterizedTest
 @ValueSource(strings = {"ftp://example.com", "/path/only", "https://", "not a url", ""})
 void createLink_invalidUrls_return400(String url) throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":\"" + url + "\"}"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.error").exists())
 .andExpect(jsonPath("$.message").exists());
 }

 @Test
 void createLink_missingLongUrl_returns400() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{}"))
 .andExpect(status().isBadRequest());
 }

 @Test
 void createLink_invalidJson_returns400() throws Exception {
 mockMvc.perform(post("/api/links")
 .contentType(MediaType.APPLICATION_JSON)
 .content("{\"longUrl\":"))
 .andExpect(status().isBadRequest())
 .andExpect(jsonPath("$.status", is(400)));
 }

 @Test
 void stats_zeroClicks_returnsEmpty() throws Exception {
 String code = createLink("https://example.com/stats0");
 mockMvc.perform(get("/api/links/" + code + "/stats"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.code", is(code)))
 .andExpect(jsonPath("$.longUrl", is("https://example.com/stats0")))
 .andExpect(jsonPath("$.totalClicks", is(0)))
 .andExpect(jsonPath("$.recentClicks", hasSize(0)));
 }

 @Test
 void stats_unknownCode_returns404() throws Exception {
 mockMvc.perform(get("/api/links/ZZZZZZZ/stats"))
 .andExpect(status().isNotFound())
 .andExpect(jsonPath("$.status", is(404)))
 .andExpect(jsonPath("$.error").exists());
 }

 @Test
 void redirect_knownCode_returns302AndRecordsClick() throws Exception {
 String code = createLink("https://example.com/target");
 mockMvc.perform(get("/" + code).header("User-Agent", "Mozilla/5.0 (test)"))
 .andExpect(status().isFound())
 .andExpect(header().string("Location", "https://example.com/target"));

 mockMvc.perform(get("/api/links/" + code + "/stats"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks", is(1)))
 .andExpect(jsonPath("$.recentClicks", hasSize(1)))
 .andExpect(jsonPath("$.recentClicks[0].userAgent", is("Mozilla/5.0 (test)")))
 .andExpect(jsonPath("$.recentClicks[0].timestamp").exists());
 }

 @Test
 void redirect_noUserAgent_recordsNullUserAgent() throws Exception {
 String code = createLink("https://example.com/noua");
 mockMvc.perform(get("/" + code))
 .andExpect(status().isFound());

 mockMvc.perform(get("/api/links/" + code + "/stats"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.recentClicks[0].userAgent", nullValue()));
 }

 @Test
 void redirect_unknownCode_returns404() throws Exception {
 mockMvc.perform(get("/QQQQQQQ"))
 .andExpect(status().isNotFound())
 .andExpect(jsonPath("$.status", is(404)));
 }

 @Test
 void stats_recentClicksBoundedToTenNewestFirst() throws Exception {
 String code = createLink("https://example.com/many");
 for (int i = 0; i < 25; i++) {
 mockMvc.perform(get("/" + code).header("User-Agent", "ua-" + i))
 .andExpect(status().isFound());
 }
 mockMvc.perform(get("/api/links/" + code + "/stats"))
 .andExpect(status().isOk())
 .andExpect(jsonPath("$.totalClicks", is(25)))
 .andExpect(jsonPath("$.recentClicks", hasSize(10)))
 .andExpect(jsonPath("$.recentClicks[0].userAgent", is("ua-24")))
 .andExpect(jsonPath("$.recentClicks[9].userAgent", is("ua-15")));
 }

 @Test
 void codes_areCaseSensitiveAndDistinct() throws Exception {
 String code = createLink("https://example.com/case");
 String swapped = code.chars()
 .mapToObj(c -> Character.isUpperCase(c)
 ? String.valueOf((char) Character.toLowerCase(c))
 : String.valueOf((char) Character.toUpperCase(c)))
 .reduce("", String::concat);
 if (!swapped.equals(code)) {
 mockMvc.perform(get("/api/links/" + swapped + "/stats"))
 .andExpect(status().isNotFound());
 }
 }
}
