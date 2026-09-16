package com.wi.backend;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Entry point for Wi's minimal backend service. Per CRITERIA.md §5, this
 * service owns only push-notification triggering and remote config — it
 * must never receive, store, or transit user content.
 */
@SpringBootApplication
public class WiBackendApplication {
    public static void main(String[] args) {
        SpringApplication.run(WiBackendApplication.class, args);
    }
}
