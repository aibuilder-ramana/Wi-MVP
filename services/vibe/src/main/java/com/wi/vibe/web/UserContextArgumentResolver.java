package com.wi.vibe.web;

import org.springframework.core.MethodParameter;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.support.WebDataBinderFactory;
import org.springframework.web.context.request.NativeWebRequest;
import org.springframework.web.method.support.HandlerMethodArgumentResolver;
import org.springframework.web.method.support.ModelAndViewContainer;

/**
 * Resolves {@link CurrentUser}-annotated {@link UserContext} parameters from
 * the {@code X-User-Id} header. The vibe server has no local user table; the
 * id is validated against the chat backend only when needed (user lookups via
 * the chat gateway).
 */
@Component
public class UserContextArgumentResolver implements HandlerMethodArgumentResolver {

    public static final String USER_ID_HEADER = "x-user-id";

    @Override
    public boolean supportsParameter(MethodParameter parameter) {
        return parameter.hasParameterAnnotation(CurrentUser.class)
                && UserContext.class.isAssignableFrom(parameter.getParameterType());
    }

    @Override
    public Object resolveArgument(MethodParameter parameter, ModelAndViewContainer mavContainer,
                                  NativeWebRequest webRequest, WebDataBinderFactory binderFactory) {
        String header = webRequest.getHeader(USER_ID_HEADER);
        if (header == null || header.isBlank()) {
            throw new IllegalArgumentException("Missing " + USER_ID_HEADER + " header");
        }
        try {
            return new UserContext(Long.parseLong(header.trim()), null, null);
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("Invalid " + USER_ID_HEADER + " header: " + header);
        }
    }
}