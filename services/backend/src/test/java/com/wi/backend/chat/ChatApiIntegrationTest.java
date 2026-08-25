package com.wi.backend.chat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * End-to-end HTTP tests for the chat module: the happy path plus the error
 * contract (400 for unknown ids / bad bodies, never 500).
 *
 * Callers are identified by the {@code X-User-Id} header, resolved into a
 * {@code UserContext} by the argument resolver.
 *
 * H2 is shared across test methods (DB_CLOSE_DELAY=-1), so ids are never
 * hardcoded — each test derives them from API responses instead.
 */
@SpringBootTest
@AutoConfigureMockMvc
class ChatApiIntegrationTest {

    @Autowired
    private MockMvc mvc;

    @Test
    void directThreadHappyPath() throws Exception {
        long aliceId = register("+910000000001", "Alice");
        long bobId = register("+910000000002", "Bob");

        long threadId = createDirectThread(aliceId, "+910000000002");

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "plans for the week?"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.body").value("plans for the week?"));
        // Bob sees the message too — it was sent to the whole thread.
        mvc.perform(get("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].senderId").value(aliceId));
    }

    @Test
    void createGroupAndEnforceEightPersonLimit() throws Exception {
        long aliceId = register("+910000000001", "Alice");

        StringBuilder phones = new StringBuilder();
        for (int i = 0; i < 7; i++) {
            String phone = "+9100000001" + String.format("%02d", i + 1);
            register(phone, "Member" + (i + 1));
            phones.append(phones.length() == 0 ? "" : ", ").append("\"").append(phone).append("\"");
        }

        long threadId = createGroup(aliceId, "Unit 7 crew", phones.toString());

        long ninthId = register("+910000000108", "Niner");
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(ninthId)))
                .andExpect(status().isBadRequest());
    }

    @Test
    void missingUserHeaderReturns400() throws Exception {
        mvc.perform(post("/api/threads/direct")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000002"}
                                """))
                .andExpect(status().isBadRequest());
    }

    @Test
    void unknownUserReturns400() throws Exception {
        mvc.perform(post("/api/threads/direct")
                        .header("X-User-Id", "999999")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000002"}
                                """))
                .andExpect(status().isBadRequest());
    }

    @Test
    void unknownThreadReturns400() throws Exception {
        mvc.perform(get("/api/threads/999999/messages"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void nonMemberCannotSendReturns400() throws Exception {
        long aliceId = register("+910000000001", "Alice");
        // Thread invitee is an unregistered phone -> only an invitation exists,
        // so they are not a member yet.
        long threadId = createDirectThread(aliceId, "+910000000099");
        long ursulaId = register("+910000000003", "Ursula");

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", ursulaId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "not a member"}
                                """))
                .andExpect(status().isBadRequest());
    }

    @Test
    void missingBodyFieldsReturn400() throws Exception {
        mvc.perform(post("/api/users")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void leaveThreadAndRemoveMember() throws Exception {
        long aliceId = register("+910000000001", "Alice");
        long bobId = register("+910000000002", "Bob");
        long threadId = createDirectThread(aliceId, "+910000000002");

        mvc.perform(delete("/api/threads/" + threadId + "/members/" + bobId)
                        .header("X-User-Id", aliceId))
                .andExpect(status().isOk());

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "still a member?"}
                                """))
                .andExpect(status().isBadRequest());
    }

    private long parseId(String body) {
        // {"id":N,...} — parse the id without pulling in a JSON library.
        return Long.parseLong(body.split("\"id\":")[1].split(",")[0].trim());
    }

    private long register(String phone, String name) throws Exception {
        String body = mvc.perform(post("/api/users")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"phone": "%s", "displayName": "%s"}
                                """.formatted(phone, name)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.phone").value(phone))
                .andReturn().getResponse().getContentAsString();
        return parseId(body);
    }

    private long createDirectThread(long creatorId, String inviteePhone) throws Exception {
        String body = mvc.perform(post("/api/threads/direct")
                        .header("X-User-Id", creatorId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "%s"}
                                """.formatted(inviteePhone)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.kind").value("DIRECT"))
                .andReturn().getResponse().getContentAsString();
        return parseId(body);
    }

    private long createGroup(long creatorId, String title, String memberPhonesJson) throws Exception {
        String body = mvc.perform(post("/api/threads/groups")
                        .header("X-User-Id", creatorId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"title": "%s", "memberPhones": [%s]}
                                """.formatted(title, memberPhonesJson)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.kind").value("GROUP"))
                .andExpect(jsonPath("$.acceptedMembers").value(8))
                .andReturn().getResponse().getContentAsString();
        return parseId(body);
    }
}