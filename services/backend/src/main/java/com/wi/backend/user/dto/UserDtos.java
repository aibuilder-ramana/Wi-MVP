package com.wi.backend.user.dto;

import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import jakarta.validation.constraints.NotBlank;

import java.time.Instant;
import java.util.List;

public final class UserDtos {

    private UserDtos() {
    }

    public record RegisterUserRequest(
            @NotBlank String phone,
            @NotBlank String displayName) {
    }

    public record UserResponse(
            Long id, String phone, String displayName, Instant createdAt,
            Instant lastActiveAt, List<MediaResponse> media, String publicKey) {
    }

    public record UpdatePublicKeyRequest(@NotBlank String publicKey) {
    }
}