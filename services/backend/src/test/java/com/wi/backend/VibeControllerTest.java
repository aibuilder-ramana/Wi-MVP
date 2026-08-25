package com.wi.backend;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
public class VibeControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ObjectMapper objectMapper;

    @Test
    void postSuggest_returnsZero() throws Exception {
        String body = "{\"query\":\"weekend brunch\"}";
        mockMvc.perform(post("/api/vibe/suggest")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.query").value("weekend brunch"))
                .andExpect(jsonPath("$.count").value(0))
                .andExpect(jsonPath("$.suggestions").isEmpty());
    }

    @Test
    void getSuggestions_returnsZero() throws Exception {
        mockMvc.perform(get("/api/vibe/suggestions").param("q", "hello"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.query").value("hello"))
                .andExpect(jsonPath("$.count").value(0))
                .andExpect(jsonPath("$.suggestions").isEmpty());
    }

    @Test
    void postSuggest_empty_returnsZero() throws Exception {
        String body = "{\"query\":\"\"}";
        mockMvc.perform(post("/api/vibe/suggest")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.count").value(0));
    }

    @Test
    void healthOk() throws Exception {
        mockMvc.perform(get("/api/vibe/health"))
                .andExpect(status().isOk());
    }
}
