package com.wi.backend.chat.service;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import com.wi.backend.user.entity.User;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

/**
 * Sends SMS invite link to non-Wi members when a direct/group invite is created.
 * If Twilio env vars are not set, just logs (stub) — MVP remains runnable without real SMS.
 * Set: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, WI_INVITE_BASE_URL
 */
@Service
public class SmsInviteService {

    private static final Logger log = LoggerFactory.getLogger(SmsInviteService.class);
    private final HttpClient http = HttpClient.newHttpClient();

    @Value("${TWILIO_ACCOUNT_SID:}")
    private String accountSid;

    @Value("${TWILIO_AUTH_TOKEN:}")
    private String authToken;

    @Value("${TWILIO_FROM_NUMBER:}")
    private String fromNumber;

    @Value("${WI_INVITE_BASE_URL:https://wi-backend-z5d0.onrender.com/invite}")
    private String inviteBaseUrl;

    public boolean isStub() {
        return accountSid == null || accountSid.isBlank() || authToken == null || authToken.isBlank() || fromNumber == null || fromNumber.isBlank();
    }

    public void sendDirectInvite(ChatThread thread, Invitation invitation, User invitedBy) {
        String inviteePhone = invitation.getInviteePhone();
        String inviterName = invitedBy.getDisplayName();
        String threadTitle = thread.getTitle() != null ? thread.getTitle() : "a direct chat";
        String link = inviteBaseUrl + "/" + invitation.getId() + "?thread=" + thread.getId();
        String body = inviterName + " invited you to " + threadTitle + " on Wi. Join: " + link + " — Install Wi and sign up with this number to accept.";
        sendSms(inviteePhone, body);
    }

    public void sendRawSms(String toPhone, String body) {
        sendSms(toPhone, body);
    }

    private void sendSms(String toPhone, String body) {
        if (accountSid.isBlank() || authToken.isBlank() || fromNumber.isBlank()) {
            log.info("[SMS-STUB] To: {} Body: {}", toPhone, body);
            return;
        }
        try {
            String form = "To=" + URLEncoder.encode(toPhone, StandardCharsets.UTF_8)
                    + "&From=" + URLEncoder.encode(fromNumber, StandardCharsets.UTF_8)
                    + "&Body=" + URLEncoder.encode(body, StandardCharsets.UTF_8);
            String cred = Base64.getEncoder().encodeToString((accountSid + ":" + authToken).getBytes(StandardCharsets.UTF_8));
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create("https://api.twilio.com/2010-04-01/Accounts/" + accountSid + "/Messages.json"))
                    .header("Authorization", "Basic " + cred)
                    .header("Content-Type", "application/x-www-form-urlencoded")
                    .POST(HttpRequest.BodyPublishers.ofString(form))
                    .build();
            HttpResponse<String> res = http.send(req, HttpResponse.BodyHandlers.ofString());
            if (res.statusCode() >= 200 && res.statusCode() < 300) {
                log.info("[SMS-OK] To: {} Status: {}", toPhone, res.statusCode());
            } else {
                log.warn("[SMS-FAIL] To: {} Status: {} Body: {}", toPhone, res.statusCode(), res.body());
            }
        } catch (Exception e) {
            log.warn("[SMS-ERROR] To: {} Error: {}", toPhone, e.getMessage(), e);
        }
    }
}
