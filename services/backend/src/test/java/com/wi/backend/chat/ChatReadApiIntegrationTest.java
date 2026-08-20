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
 * Read-side API used by the Android chat UI: my-threads list with last
 * message preview, thread member roster, pending approval requests, and
 * user lookup by phone.
 */
@SpringBootTest
@AutoConfigureMockMvc
class ChatReadApiIntegrationTest {

    @Autowired
    private MockMvc mvc;

    @Test
    void myThreadsIncludeLastMessagePreview() throws Exception {
        long aliceId = register("+910000000021", "Alice");
        long bobId = register("+910000000022", "Bob");
        long threadId = createDirectThread(aliceId, "+910000000022");

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "see you at the exact spot"}
                                """))
                .andExpect(status().isOk());

        mvc.perform(get("/api/threads")
                        .header("X-User-Id", aliceId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].kind").value("DIRECT"))
                .andExpect(jsonPath("$[0].acceptedMembers").value(2))
                .andExpect(jsonPath("$[0].lastMessageBody").value("see you at the exact spot"))
                .andExpect(jsonPath("$[0].lastMessageSenderName").value("Bob"))
                .andExpect(jsonPath("$[0].lastMessageAt").isNotEmpty());
    }

    @Test
    void membersReturnsNamesPhonesAndStatuses() throws Exception {
        long aliceId = register("+910000000031", "Alice");
        long bobId = register("+910000000032", "Bob");
        long carolId = register("+910000000033", "Carol");
        long threadId = createGroup(aliceId, "Weekend crew",
                "\"+910000000032\", \"+910000000033\"");

        mvc.perform(get("/api/threads/" + threadId + "/members"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(3))
                .andExpect(jsonPath("$[?(@.userId == %d)].canAddMembers".formatted(aliceId))
                        .value(true))
                .andExpect(jsonPath("$[?(@.userId == %d)].displayName".formatted(bobId))
                        .value("Bob"))
                .andExpect(jsonPath("$[?(@.userId == %d)].phone".formatted(carolId))
                        .value("+910000000033"))
                .andExpect(jsonPath("$[?(@.userId == %d)].status".formatted(bobId))
                        .value("ACCEPTED"));
    }

    @Test
    void pendingApprovalsFlowThroughDecide() throws Exception {
        long aliceId = register("+910000000041", "Alice");
        long bobId = register("+910000000042", "Bob");

        long vibeId = createVibe(aliceId, "Morning run crew");
        addRecommendation(vibeId, aliceId, bobId);
        long threadId = endVibe(vibeId, aliceId);

        mvc.perform(get("/api/approvals/pending")
                        .header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].threadId").value(threadId))
                .andExpect(jsonPath("$[0].threadTitle").value("running"))
                .andExpect(jsonPath("$[0].requesterName").value("Alice"))
                .andExpect(jsonPath("$[0].status").value("PENDING"));

        mvc.perform(post("/api/threads/" + threadId + "/approvals/decide")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"approve": true}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("APPROVED"));

        mvc.perform(get("/api/approvals/pending")
                        .header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));
    }

    @Test
    void byPhoneLookupReturnsUserOr400() throws Exception {
        long aliceId = register("+910000000051", "Alice");

        mvc.perform(get("/api/users/by-phone/+910000000051"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.id").value(aliceId))
                .andExpect(jsonPath("$.displayName").value("Alice"));

        mvc.perform(get("/api/users/by-phone/+910000000099"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void adminCanInviteUnknownPhoneByNumber() throws Exception {
        long aliceId = register("+910000000061", "Alice");
        long bobId = register("+910000000062", "Bob");
        long threadId = createGroup(aliceId, "Trip crew", "\"+910000000062\"");

        mvc.perform(post("/api/threads/" + threadId + "/invitations")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000099"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.inviteePhone").value("+910000000099"))
                .andExpect(jsonPath("$.status").value("SENT"));

        // Inviting someone already on Wi is rejected: use the members endpoint instead.
        mvc.perform(post("/api/threads/" + threadId + "/invitations")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000062"}
                                """))
                .andExpect(status().isBadRequest());
    }

    @Test
    void adminCanRemovePendingAndAcceptedMembers() throws Exception {
        long aliceId = register("+910000000071", "Alice");
        long bobId = register("+910000000072", "Bob");
        long carolId = register("+910000000073", "Carol");

        // Vibe creates Bob as a PENDING_APPROVAL member.
        long vibeId = createVibe(aliceId, "Book club");
        addRecommendation(vibeId, aliceId, bobId);
        long threadId = endVibe(vibeId, aliceId);
        mvc.perform(get("/api/threads/" + threadId + "/members"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[?(@.userId == %d)].status".formatted(bobId))
                        .value("PENDING_APPROVAL"));

        // Withdraw the pending invite (this used to 400 with "Not an accepted member").
        mvc.perform(delete("/api/threads/" + threadId + "/members/" + bobId)
                        .header("X-User-Id", aliceId))
                .andExpect(status().isOk());
        mvc.perform(get("/api/threads/" + threadId + "/members"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[?(@.userId == %d)].status".formatted(bobId))
                        .value("REMOVED"));

        // Bob re-added, approves, and can then be removed as an accepted member.
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(carolId)))
                .andExpect(status().isOk());
        mvc.perform(delete("/api/threads/" + threadId + "/members/" + carolId)
                        .header("X-User-Id", aliceId))
                .andExpect(status().isOk());
        mvc.perform(get("/api/threads/" + threadId + "/members"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[?(@.userId == %d)].status".formatted(carolId))
                        .value("REMOVED"));

        // A removed member can be re-added by an admin.
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(bobId)))
                .andExpect(status().isOk());
        mvc.perform(get("/api/threads/" + threadId + "/members"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[?(@.userId == %d)].status".formatted(bobId))
                        .value("ACCEPTED"));
    }

    @Test
    void nonAdminCannotAddOrRemoveMembers() throws Exception {
        long aliceId = register("+910000000081", "Alice");
        long bobId = register("+910000000082", "Bob");
        long carolId = register("+910000000083", "Carol");
        long threadId = createDirectThread(aliceId, "+910000000082");

        // Bob is a plain member; removing Alice or adding Carol must be rejected.
        mvc.perform(delete("/api/threads/" + threadId + "/members/" + aliceId)
                        .header("X-User-Id", bobId))
                .andExpect(status().isBadRequest());
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(carolId)))
                .andExpect(status().isBadRequest());
        mvc.perform(post("/api/threads/" + threadId + "/invitations")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000099"}
                                """))
                .andExpect(status().isBadRequest());
    }

    private long parseId(String body) {
        return Long.parseLong(body.split("\"id\":")[1].split(",")[0].trim());
    }

    private long register(String phone, String name) throws Exception {
        String body = mvc.perform(post("/api/users")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"phone": "%s", "displayName": "%s"}
                                """.formatted(phone, name)))
                .andExpect(status().isOk())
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
                .andReturn().getResponse().getContentAsString();
        return parseId(body);
    }

    private long createVibe(long creatorId, String description) throws Exception {
        String body = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", creatorId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "running", "description": "%s"}
                                """.formatted(description)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        return parseId(body);
    }

    private void addRecommendation(long vibeId, long creatorId, long personId) throws Exception {
        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", creatorId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "add", "personId": %d}
                                """.formatted(personId)))
                .andExpect(status().isOk());
    }

    private long endVibe(long vibeId, long creatorId) throws Exception {
        String body = mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", creatorId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.threadId").isNotEmpty())
                .andReturn().getResponse().getContentAsString();
        return Long.parseLong(body.split("\"threadId\":")[1].split("[},]")[0].trim());
    }
}