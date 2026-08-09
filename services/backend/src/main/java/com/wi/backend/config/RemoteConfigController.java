package com.wi.backend.config;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Stub remote config endpoint — feature flags and non-personal copy/content
 * updates only. Per CRITERIA.md §5, nothing served here is derived from or
 * scoped to an individual user's content.
 */
@RestController
public class RemoteConfigController {

    @GetMapping("/v1/config")
    public Map<String, Object> getConfig() {
        return Map.of(
            "minSupportedAppVersion", "0.1.0",
            "featureFlags", Map.of()
        );
    }
}
