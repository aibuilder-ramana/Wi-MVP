package com.wi.backend.user.controller;

import com.wi.backend.user.dto.OtpDtos.SendOtpRequest;
import com.wi.backend.user.dto.OtpDtos.SendOtpResponse;
import com.wi.backend.user.dto.OtpDtos.VerifyOtpRequest;
import com.wi.backend.user.dto.OtpDtos.UpdateNameRequest;
import com.wi.backend.user.dto.UserDtos.UserResponse;
import com.wi.backend.user.service.OtpService;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/auth")
public class AuthController {

    private final OtpService otpService;

    public AuthController(OtpService otpService) {
        this.otpService = otpService;
    }

    @PostMapping("/send-otp")
    public SendOtpResponse sendOtp(@Valid @RequestBody SendOtpRequest request) {
        otpService.sendOtp(request.phone());
        return new SendOtpResponse(true, "OTP sent to " + request.phone());
    }

    @PostMapping("/verify-otp")
    public UserResponse verifyOtp(@Valid @RequestBody VerifyOtpRequest request) {
        return otpService.verifyOtp(request.phone(), request.code(), request.displayName());
    }

    @PutMapping("/users/{userId}/name")
    public UserResponse updateName(@PathVariable Long userId, @Valid @RequestBody UpdateNameRequest request) {
        return otpService.updateDisplayName(userId, request.displayName());
    }
}
