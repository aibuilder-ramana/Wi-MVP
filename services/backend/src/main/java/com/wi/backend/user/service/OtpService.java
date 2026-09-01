package com.wi.backend.user.service;

import com.wi.backend.chat.service.MembershipService;
import com.wi.backend.chat.service.SmsInviteService;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.user.dto.UserDtos.UserResponse;
import com.wi.backend.user.entity.Otp;
import com.wi.backend.user.entity.User;
import com.wi.backend.user.repository.OtpRepository;
import com.wi.backend.media.dao.MediaDao;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.security.SecureRandom;
import java.time.Instant;
import java.time.temporal.ChronoUnit;

@Service
public class OtpService {

    private static final Logger log = LoggerFactory.getLogger(OtpService.class);
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final int EXPIRY_MINUTES = 5;

    private final OtpRepository otpRepository;
    private final UserDao userDao;
    private final MediaDao mediaDao;
    private final SmsInviteService smsInviteService;
    private final MembershipService membershipService;

    public OtpService(OtpRepository otpRepository, UserDao userDao, MediaDao mediaDao, SmsInviteService smsInviteService,
                      MembershipService membershipService) {
        this.otpRepository = otpRepository;
        this.userDao = userDao;
        this.mediaDao = mediaDao;
        this.smsInviteService = smsInviteService;
        this.membershipService = membershipService;
    }

    private String normalizePhone(String raw) {
        String digits = raw.replaceAll("[^0-9]", "");
        if (raw.trim().startsWith("+")) return "+" + digits;
        // Default to +91 for Indian numbers (app uses +91)
        if (digits.length() == 10) return "+91" + digits;
        if (digits.startsWith("91") && digits.length() == 12) return "+" + digits;
        return raw.startsWith("+") ? raw : "+" + digits;
    }

    @Transactional
    public String sendOtp(String rawPhone) {
        String phone = normalizePhone(rawPhone);
        String code = String.format("%06d", RANDOM.nextInt(1_000_000));
        Instant expires = Instant.now().plus(EXPIRY_MINUTES, ChronoUnit.MINUTES);
        // Invalidate previous unused OTPs for this phone (optional)
        otpRepository.findTopByPhoneAndUsedFalseOrderByCreatedAtDesc(phone).ifPresent(prev -> {
            prev.setUsed(true);
            otpRepository.save(prev);
        });
        otpRepository.save(new Otp(phone, code, expires));
        String body = "Your Wi OTP is " + code + ". Expires in " + EXPIRY_MINUTES + " min. Don't share.";
        smsInviteService.sendRawSms(phone, body);
        log.info("[OTP] Generated for {} code {} expires {}", phone, code, expires);
        return code;
    }

    @Transactional
    public UserResponse verifyOtp(String rawPhone, String code, String displayName) {
        String phone = normalizePhone(rawPhone);
        Otp otp = otpRepository.findByPhoneAndCodeAndUsedFalse(phone, code)
                .orElseThrow(() -> new IllegalArgumentException("Invalid OTP"));
        if (otp.isUsed()) throw new IllegalArgumentException("OTP already used");
        if (Instant.now().isAfter(otp.getExpiresAt())) throw new IllegalArgumentException("OTP expired");
        otp.setUsed(true);
        otpRepository.save(otp);
        // Create or update user in Wi DB; displayName from Meet screen if provided
        String name = (displayName != null && !displayName.trim().isEmpty()) ? displayName.trim() : phone;
        User user = userDao.findByPhoneOrCreate(phone, name);
        // If user existed but displayName different, update it
        if (displayName != null && !displayName.trim().isEmpty() && !user.getDisplayName().equals(displayName.trim())) {
            user.setDisplayName(displayName.trim());
        }
        // Resolve any SMS invitations sent to this phone before they were on Wi — this is the
        // only place that ever turns a SENT invitation into real thread membership, since there's
        // no deep-link handling on the invite SMS link.
        membershipService.acceptAllPendingInvitationsFor(user);
        return toResponse(user);
    }

    @Transactional
    public UserResponse updateDisplayName(Long userId, String displayName) {
        User user = userDao.getById(userId);
        user.setDisplayName(displayName.trim());
        return toResponse(user);
    }

    private UserResponse toResponse(User user) {
        return new UserResponse(user.getId(), user.getPhone(), user.getDisplayName(), user.getCreatedAt(),
                user.getLastActiveAt(),
                mediaDao.listForUser(user.getId()).stream()
                        .map(m -> new com.wi.backend.media.dto.MediaDtos.MediaResponse(m.getId(), m.getKind().name(), m.getUrl(), m.getContentType(), m.getSizeBytes(), m.getCreatedAt()))
                        .toList());
    }
}
