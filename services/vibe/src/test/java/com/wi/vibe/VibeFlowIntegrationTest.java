package com.wi.vibe;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.web.client.RestClient;

import static org.springframework.test.web.client.ExpectedCount.once;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.header;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * The vibe server in isolation: the chat backend (users, thread creation) is
 * stubbed over MockRestServiceServer, so this verifies the whole vibe API
 * surface — create, auto-suggest the circle, add (dedupe), remove, finalize —
 * without a second server.
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:vibetest;DB_CLOSE_DELAY=-1",
        "spring.jpa.hibernate.ddl-auto=create-drop",
        "wi.chat-base-url=http://chat-backend.test",
})
@AutoConfigureMockMvc
class VibeFlowIntegrationTest {

    @Autowired
    private MockMvc mvc;

    @Autowired
    private RestClient.Builder chatRestClientBuilder;

    @Autowired
    private com.wi.vibe.service.ChatGateway chatGateway;

    private MockRestServiceServer chat;

    private static final String ALICE_JSON = """
            {"id":7,"phone":"+910000000007","displayName":"Alice"}
            """;
    private static final String BOB_JSON = """
            {"id":8,"phone":"+910000000008","displayName":"Bob"}
            """;

    @BeforeEach
    void bindChatBackendMock() {
        chatGateway.resetClient();
        chat = MockRestServiceServer.bindTo(chatRestClientBuilder).build();
    }

    private long createVibe(String topic, String description) throws Exception {
        String body = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", 7)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "%s", "description": "%s"}
                                """.formatted(topic, description)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        return Long.parseLong(body.split("\"id\":")[1].split(",")[0].trim());
    }

    private void decide(long vibeId, String action, Long personId) throws Exception {
        String body = """
                {"action": "%s"%s}
                """.formatted(action, personId == null ? "" : ", \"personId\": " + personId);
        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", 7)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk());
    }

    @Test
    void createAutoSuggestsCircleAddsDedupeAndFinalizesIntoGroup() throws Exception {
        // All expectations are registered up front (unordered matching).
        chat.expect(once(), requestTo("http://chat-backend.test/api/users/7"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess(ALICE_JSON, MediaType.APPLICATION_JSON));
        chat.expect(once(), requestTo("http://chat-backend.test/api/users"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess(
                        "[" + ALICE_JSON + "," + BOB_JSON + "]", MediaType.APPLICATION_JSON));
        chat.expect(once(), requestTo("http://chat-backend.test/api/users/8"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess(BOB_JSON, MediaType.APPLICATION_JSON));
        chat.expect(once(), requestTo("http://chat-backend.test/api/users/8"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess(BOB_JSON, MediaType.APPLICATION_JSON));
        chat.expect(once(), requestTo("http://chat-backend.test/api/threads/groups"))
                .andExpect(method(HttpMethod.POST))
                .andExpect(header("X-User-Id", "7"))
                .andExpect(org.springframework.test.web.client.match.MockRestRequestMatchers
                        .jsonPath("$.title").value("vibe"))
                .andExpect(org.springframework.test.web.client.match.MockRestRequestMatchers
                        .jsonPath("$.memberPhones[0]").value("+910000000008"))
                .andExpect(org.springframework.test.web.client.match.MockRestRequestMatchers
                        .jsonPath("$.approveFirst").value(true))
                .andRespond(withSuccess("{\"id\":42}", MediaType.APPLICATION_JSON));

        // Create validates the creator against the chat backend.
        long vibeId = createVibe("vibe", "help me pick a laptop");

        mvc.perform(get("/api/vibes/" + vibeId + "/recommendations"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].suggestedUserId").value(8))
                .andExpect(jsonPath("$[0].displayName").value("Bob"))
                .andExpect(jsonPath("$[0].score").value(0.5))
                .andExpect(jsonPath("$[0].state").value("SUGGESTED"));

        // Adding the already-suggested Bob must not duplicate him (no chat round-trip).
        decide(vibeId, "add", 8L);
        mvc.perform(get("/api/vibes/" + vibeId + "/recommendations"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1));

        // Removing a suggestion works by recommendation id.
        decide(vibeId, "remove", 1L);
        mvc.perform(get("/api/vibes/" + vibeId + "/recommendations"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));

        // Re-add, then finalize: the chat backend creates the group (approve-first).
        decide(vibeId, "add", 8L);

        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", 7)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("DONE"))
                .andExpect(jsonPath("$.threadId").value(42));

        // Finalizing again is idempotent — no second group is created.
        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", 7)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.threadId").value(42));
    }

    @Test
    void doneWithNobodyPickedCreatesEmptyGroup() throws Exception {
        chat.expect(once(), requestTo("http://chat-backend.test/api/users/7"))
                .andRespond(withSuccess(ALICE_JSON, MediaType.APPLICATION_JSON));
        chat.expect(once(), requestTo("http://chat-backend.test/api/threads/groups"))
                .andExpect(org.springframework.test.web.client.match.MockRestRequestMatchers
                        .jsonPath("$.memberPhones").isEmpty())
                .andExpect(org.springframework.test.web.client.match.MockRestRequestMatchers
                        .jsonPath("$.approveFirst").value(true))
                .andRespond(withSuccess("{\"id\":43}", MediaType.APPLICATION_JSON));

        long vibeId = createVibe("lunch", "grab lunch");

        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", 7)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.threadId").value(43));
    }
}