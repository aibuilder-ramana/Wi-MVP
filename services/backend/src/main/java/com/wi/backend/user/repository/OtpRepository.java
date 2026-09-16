package com.wi.backend.user.repository;

import com.wi.backend.user.entity.Otp;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface OtpRepository extends JpaRepository<Otp, Long> {
    Optional<Otp> findTopByPhoneAndUsedFalseOrderByCreatedAtDesc(String phone);
    Optional<Otp> findByPhoneAndCodeAndUsedFalse(String phone, String code);
}
