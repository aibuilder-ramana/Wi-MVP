package com.wi.backend.chat.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * Request payloads for the chat module.
 *
 * Actor identity (who is doing the action) is deliberately not part of these
 * payloads: it comes from the authenticated {@code X-User-Id} header and is
 * passed down as a {@code Long userId} from the controllers.
 */
public final class RequestDtos {

    private RequestDtos() {
    }

    public record CreateDirectThreadRequest(
            @NotBlank String inviteePhone,
            String title) {
    }

    public record CreateGroupRequest(
            @NotBlank String title,
            @NotEmpty List<@NotBlank String> memberPhones) {
    }

    public record SendMessageRequest(
            @NotBlank @Size(max = 4000) String body) {
    }

    public record InviteRequest(
            @NotBlank String inviteePhone) {
    }

    public record ApproveRequest(boolean approve) {
    }

    public record UpdateTitleRequest(@NotBlank String title) {
    }

    public record AddMemberRequest(@NotNull Long newUserId) {
    }

    public record TypingRequest(boolean typing) {
    }

    // Vibe DTOs moved to canonical com.wi.backend.vibe.dto.VibeDtos
    // to avoid duplication — import vibe.CreateVibeRequest / VibeDecisionRequest there.
}