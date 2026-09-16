package com.wi.backend.user.web;

/**
 * The current caller, resolved from the {@code X-User-Id} request header by
 * {@link UserContextArgumentResolver} and injected into controllers via
 * {@link CurrentUser}.
 *
 * <p>There is no auth system yet — the header simply names an existing Wi
 * user. When real authentication lands (JWT, session, ...), this record and
 * the resolver are the single place that changes; controllers and services
 * keep working on this context untouched.
 */
public record UserContext(Long id, String phone, String displayName) {
}