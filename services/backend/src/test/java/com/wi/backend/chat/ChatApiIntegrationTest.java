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
    void deleteGroupWithMessagesAndInvitationsDoesNotViolateForeignKeys() throws Exception {
        long aliceId = register("+910000000030", "AliceD");
        long bobId = register("+910000000031", "BobD");
        long threadId = createDirectThread(aliceId, "+910000000031");

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "one"}
                                """))
                .andExpect(status().isOk());
        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "two"}
                                """))
                .andExpect(status().isOk());

        // An SMS invite to a not-yet-registered phone leaves an open Invitation row on this thread too.
        mvc.perform(post("/api/threads/" + threadId + "/invitations")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000032"}
                                """));

        mvc.perform(delete("/api/threads/" + threadId).header("X-User-Id", aliceId))
                .andExpect(status().isOk());

        mvc.perform(get("/api/threads/" + threadId + "/messages").header("X-User-Id", aliceId))
                .andExpect(status().isBadRequest());
    }

    @Test
    void deleteVibeGroupUnlinksVibeInsteadOfBreakingIt() throws Exception {
        long aliceId = register("+910000000033", "AliceV");
        long erinId = register("+910000000034", "ErinV");

        String vibeBody = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "book club"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long vibeId = parseId(vibeBody);

        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "add", "personId": %d}
                                """.formatted(erinId)))
                .andExpect(status().isOk());
        String doneBody = mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long threadId = Long.parseLong(doneBody.split("\"threadId\":")[1].split("[,}]")[0].trim());

        // Erin still has an open approval request on this thread when it gets deleted.
        mvc.perform(delete("/api/threads/" + threadId).header("X-User-Id", aliceId))
                .andExpect(status().isOk());

        // The vibe post row itself survives (only unlinked from the deleted thread) — if it had been
        // cascade-deleted, this lookup (which 400s on an unknown vibe id) would fail.
        mvc.perform(get("/api/vibes/" + vibeId + "/recommendations").header("X-User-Id", aliceId))
                .andExpect(status().isOk());
    }

    @Test
    void lookupUserByPhone() throws Exception {
        register("+910000000020", "Erin");

        mvc.perform(get("/api/users/by-phone/+910000000020"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.displayName").value("Erin"));

        mvc.perform(get("/api/users/by-phone/+910000000099"))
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

        // A previous removal must not be a permanent block — the admin can add them back.
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(bobId)))
                .andExpect(status().isOk());

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "back in!"}
                                """))
                .andExpect(status().isOk());
    }

    @Test
    void groupPromotesNewAdminWhenTheOnlyAdminLeaves() throws Exception {
        long ownerId = register("+910000000070", "Owner2");
        long aliceId = register("+910000000071", "Alice2");
        long bobId = register("+910000000072", "Bob2");

        String body = mvc.perform(post("/api/threads/groups")
                        .header("X-User-Id", ownerId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"title": "Trio", "memberPhones": ["+910000000071", "+910000000072"]}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.acceptedMembers").value(3))
                .andReturn().getResponse().getContentAsString();
        long threadId = parseId(body);

        // Before the owner leaves, Alice (never an admin) can't manage the group.
        long danId = register("+910000000073", "Dan");
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(danId)))
                .andExpect(status().isBadRequest());

        mvc.perform(post("/api/threads/" + threadId + "/leave")
                        .header("X-User-Id", ownerId))
                .andExpect(status().isOk());

        // The owner was the sole admin — Alice (the earliest-joined remaining member) must have
        // been promoted automatically, or this group would be permanently unmanageable.
        mvc.perform(post("/api/threads/" + threadId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(danId)))
                .andExpect(status().isOk());
    }

    @Test
    void vibeGroupRequiresApprovalBeforeCandidateJoins() throws Exception {
        long aliceId = register("+910000000010", "Alice");
        long bobId = register("+910000000011", "Bob");

        String vibeBody = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "weekend brunch"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long vibeId = parseId(vibeBody);

        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "add", "personId": %d}
                                """.formatted(bobId)))
                .andExpect(status().isOk());

        String doneBody = mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long threadId = Long.parseLong(doneBody.split("\"threadId\":")[1].split("[,}]")[0].trim());

        // Bob was added but hasn't approved — the group must not show as an open-able thread yet.
        mvc.perform(get("/api/threads").header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));

        // Bob does see it as a pending request, with thread title + requester name filled in.
        mvc.perform(get("/api/approvals/pending").header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].threadId").value(threadId))
                .andExpect(jsonPath("$[0].threadTitle").value("weekend brunch"))
                .andExpect(jsonPath("$[0].requesterName").value("Alice"));

        // Bob can't read messages until he's an accepted member.
        mvc.perform(get("/api/threads/" + threadId + "/messages").header("X-User-Id", bobId))
                .andExpect(status().isBadRequest());

        // Bob approves -> now an accepted member, thread shows up, no longer pending.
        mvc.perform(post("/api/threads/" + threadId + "/approvals/decide")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"approve": true}
                                """))
                .andExpect(status().isOk());

        mvc.perform(get("/api/threads").header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].id").value(threadId));

        mvc.perform(get("/api/approvals/pending").header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));

        mvc.perform(get("/api/threads/" + threadId + "/messages").header("X-User-Id", bobId))
                .andExpect(status().isOk());
    }

    @Test
    void vibeGroupDeclinedApprovalNeverJoins() throws Exception {
        long aliceId = register("+910000000012", "Alice2");
        long carolId = register("+910000000013", "Carol");

        String vibeBody = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "movie night"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long vibeId = parseId(vibeBody);

        mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "add", "personId": %d}
                                """.formatted(carolId)))
                .andExpect(status().isOk());

        String doneBody = mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long threadId = Long.parseLong(doneBody.split("\"threadId\":")[1].split("[,}]")[0].trim());

        mvc.perform(post("/api/threads/" + threadId + "/approvals/decide")
                        .header("X-User-Id", carolId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"approve": false}
                                """))
                .andExpect(status().isOk());

        mvc.perform(get("/api/threads").header("X-User-Id", carolId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));
        mvc.perform(get("/api/approvals/pending").header("X-User-Id", carolId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(0));
    }

    @Test
    void threadResponseCarriesOtherMemberNameAndLastMessage() throws Exception {
        long aliceId = register("+910000000040", "AliceN");
        long bobId = register("+910000000041", "BobN");
        long threadId = createDirectThread(aliceId, "+910000000041");

        // No messages yet — otherMemberName resolves the title fallback.
        mvc.perform(get("/api/threads").header("X-User-Id", aliceId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].otherMemberName").value("BobN"));

        // From Bob's side, the other member is Alice.
        mvc.perform(get("/api/threads").header("X-User-Id", bobId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].otherMemberName").value("AliceN"));

        mvc.perform(post("/api/threads/" + threadId + "/messages")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"body": "hello there"}
                                """))
                .andExpect(status().isOk());

        mvc.perform(get("/api/threads").header("X-User-Id", aliceId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].lastMessageBody").value("hello there"))
                .andExpect(jsonPath("$[0].lastMessageSenderName").value("BobN"))
                .andExpect(jsonPath("$[0].lastMessageAt").exists());
    }

    @Test
    void nonAdminCannotAddOrRemoveMembers() throws Exception {
        long aliceId = register("+910000000050", "AliceAdmin");
        long bobId = register("+910000000051", "BobNonAdmin");
        long carolId = register("+910000000052", "CarolTarget");
        String groupBody = mvc.perform(post("/api/threads/groups")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"title": "Admin Test", "memberPhones": ["+910000000051", "+910000000052"]}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long groupId = parseId(groupBody);

        // Bob is an accepted member but not an admin — must not be able to add or remove.
        long daveId = register("+910000000053", "DaveOutsider");
        mvc.perform(post("/api/threads/" + groupId + "/members")
                        .header("X-User-Id", bobId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(daveId)))
                .andExpect(status().isBadRequest());

        mvc.perform(delete("/api/threads/" + groupId + "/members/" + carolId)
                        .header("X-User-Id", bobId))
                .andExpect(status().isBadRequest());

        // Alice (the actual admin/creator) can do both.
        mvc.perform(post("/api/threads/" + groupId + "/members")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"newUserId": %d}
                                """.formatted(daveId)))
                .andExpect(status().isOk());
    }

    @Test
    void membersEndpointRequiresMembership() throws Exception {
        long aliceId = register("+910000000054", "AliceMem");
        long threadId = createDirectThread(aliceId, "+910000000055");
        long strangerId = register("+910000000056", "Stranger");

        mvc.perform(get("/api/threads/" + threadId + "/members").header("X-User-Id", strangerId))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/threads/" + threadId + "/members").header("X-User-Id", aliceId))
                .andExpect(status().isOk());
    }

    @Test
    void smsInvitedUserAutoJoinsOnVerifyOtp() throws Exception {
        long aliceId = register("+910000000057", "AliceInv");
        String newPhone = "+910000000058";

        // Alice starts a direct chat with someone not yet on Wi — creates an open Invitation.
        long threadId = createDirectThread(aliceId, newPhone);

        // The invitee signs up for real (send-otp + verify-otp), never touching any accept endpoint.
        String sendBody = mvc.perform(post("/api/auth/send-otp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"phone": "%s"}
                                """.formatted(newPhone)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        String code = sendBody.split("code: ")[1].split("[ )]")[0];

        String verifyBody = mvc.perform(post("/api/auth/verify-otp")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"phone": "%s", "code": "%s", "displayName": "NewJoiner"}
                                """.formatted(newPhone, code)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long newUserId = parseId(verifyBody);

        // No call to /invitations/accept anywhere — verify-otp alone must have resolved it.
        mvc.perform(get("/api/threads").header("X-User-Id", newUserId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].id").value(threadId));
    }

    @Test
    void vibeInviteByPhoneUsesVibesOwnThreadNotItsOwnId() throws Exception {
        long aliceId = register("+910000000014", "Alice3");
        long daveId = register("+910000000015", "Dave");

        String vibeBody = mvc.perform(post("/api/vibes")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"topic": "board games"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long vibeId = parseId(vibeBody);

        String doneBody = mvc.perform(post("/api/vibes/" + vibeId + "/decide")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"action": "done"}
                                """))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        long threadId = Long.parseLong(doneBody.split("\"threadId\":")[1].split("[,}]")[0].trim());

        // vibeId and threadId are independent sequences — this must resolve via the vibe's own thread, not treat vibeId as a threadId.
        mvc.perform(post("/api/vibes/" + vibeId + "/invite")
                        .header("X-User-Id", aliceId)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"inviteePhone": "+910000000015"}
                                """))
                .andExpect(status().isOk());

        mvc.perform(get("/api/approvals/pending").header("X-User-Id", daveId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(1))
                .andExpect(jsonPath("$[0].threadId").value(threadId));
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