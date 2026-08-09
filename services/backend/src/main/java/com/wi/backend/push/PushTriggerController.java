package com.wi.backend.push;

import jakarta.validation.constraints.NotBlank;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * Stub push-notification trigger. Real APNs/FCM wiring is deferred
 * (docs/screens.md §7) — this endpoint accepts only a device token and a
 * notification type key, never message/contact content, per CRITERIA.md §5.
 */
@RestController
public class PushTriggerController {

    public record TriggerRequest(@NotBlank String deviceToken, @NotBlank String notificationType) {}

    @PostMapping("/v1/push/trigger")
    public ResponseEntity<Void> trigger(@RequestBody TriggerRequest request) {
        // TODO: forward to APNs/FCM once real push wiring is implemented.
        return ResponseEntity.accepted().build();
    }
}
