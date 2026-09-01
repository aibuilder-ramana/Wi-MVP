package com.wi.backend.chat.dto;

import com.wi.backend.media.dto.MediaDtos.MediaResponse;

import java.time.Instant;
import java.util.List;

public final class ChatDtos {

    private ChatDtos() {
    }

    public record ThreadResponse(
            Long id,
            String kind,
            String title,
            Long createdBy,
            long acceptedMembers,
            /** DIRECT threads only — the other participant's name, for when title is unset. */
            String otherMemberName,
            /** Other accepted members' display names (excludes the requester) — backs the list's avatar stack. */
            List<String> memberNames,
            long messageCount,
            String lastMessageBody,
            String lastMessageSenderName,
            Instant lastMessageAt) {
    }

    public record MessageResponse(
            Long id, Long threadId, Long senderId, String body, Instant sentAt,
            List<MediaResponse> media) {
    }

    public record InvitationResponse(
            Long id, Long threadId, String inviteePhone, Long invitedBy, String status) {
    }

    public record MemberResponse(
            Long id,
            Long userId,
            String displayName,
            String phone,
            String status,
            boolean canAddMembers,
            String joinedAt,
            Instant lastActiveAt) {
    }

    public record ApprovalResponse(
            Long id, Long threadId, String threadTitle, Long candidateId,
            Long requestedBy, String requesterName, String status) {
    }

    // Vibe DTOs moved to canonical com.wi.backend.vibe.dto.VibeDtos
    // to avoid duplication — import vibe.VibeResponse / RecommendationResponse there.

    public record PresenceEvent(
            Long threadId, Long userId, String status) {
    }

    public record TypingEvent(
            Long threadId, Long userId, boolean typing) {
    }
}