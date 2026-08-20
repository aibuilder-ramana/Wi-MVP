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
            String lastMessageBody,
            String lastMessageSenderName,
            Instant lastMessageAt) {
    }

    public record MemberResponse(
            Long id, Long userId, String displayName, String phone,
            String status, boolean canAddMembers, Instant joinedAt) {
    }

    public record MessageResponse(
            Long id, Long threadId, Long senderId, String body, Instant sentAt,
            List<MediaResponse> media) {
    }

    public record InvitationResponse(
            Long id, Long threadId, String inviteePhone, Long invitedBy, String status) {
    }

    public record ApprovalResponse(
            Long id, Long threadId, String threadTitle, Long candidateId,
            Long requestedBy, String requesterName, String status) {
    }

    public record VibeResponse(
            Long id,
            String topic,
            String description,
            Long createdBy,
            String status,
            Long threadId) {
    }

    public record RecommendationResponse(
            Long id, Long vibePostId, Long suggestedUserId, String displayName,
            String phone, double score, String state) {
    }

    public record PresenceEvent(
            Long threadId, Long userId, String status) {
    }

    public record TypingEvent(
            Long threadId, Long userId, boolean typing) {
    }
}