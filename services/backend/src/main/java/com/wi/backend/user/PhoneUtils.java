package com.wi.backend.user;

/**
 * Every phone number that reaches the backend must go through this before it's compared,
 * stored, or looked up — otherwise the same person's number can be stored as "+919433377777"
 * (OTP login, which always normalizes) but looked up as "9433377777" (a direct-chat invite
 * carrying a raw device-contact number), silently failing to match despite being the same user.
 */
public final class PhoneUtils {

    private PhoneUtils() {
    }

    public static String normalize(String raw) {
        String digits = raw.replaceAll("[^0-9]", "");
        if (raw.trim().startsWith("+")) return "+" + digits;
        // Default to +91 for Indian numbers (app uses +91)
        if (digits.length() == 10) return "+91" + digits;
        if (digits.startsWith("91") && digits.length() == 12) return "+" + digits;
        return raw.startsWith("+") ? raw : "+" + digits;
    }
}
