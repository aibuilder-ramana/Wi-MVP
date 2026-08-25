package com.wi.backend.media.dto;

import jakarta.validation.constraints.NotBlank;

import java.time.Instant;

public final class MediaDtos {

    private MediaDtos() {
    }

    public record AttachMediaRequest(
            @NotBlank String kind,
            @NotBlank String url,
            String contentType,
            Long sizeBytes) {
    }

    public record MediaResponse(
            Long id, String kind, String url, String contentType, Long sizeBytes, Instant createdAt) {
    }
}