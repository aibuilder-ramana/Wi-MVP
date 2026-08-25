package com.wi.backend.user.dto;

import jakarta.validation.constraints.NotBlank;

public final class OtpDtos {
    private OtpDtos() {}

    public record SendOtpRequest(@NotBlank String phone) {}
    public record SendOtpResponse(boolean sent, String message) {}
    public record VerifyOtpRequest(@NotBlank String phone, @NotBlank String code, String displayName) {}
    public record UpdateNameRequest(@NotBlank String displayName) {}
}
