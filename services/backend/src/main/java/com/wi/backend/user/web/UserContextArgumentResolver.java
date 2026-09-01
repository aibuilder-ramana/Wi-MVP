package com.wi.backend.user.web;

import com.wi.backend.user.dao.UserDao;
import com.wi.backend.user.entity.User;
import org.springframework.core.MethodParameter;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.support.WebDataBinderFactory;
import org.springframework.web.context.request.NativeWebRequest;
import org.springframework.web.method.support.HandlerMethodArgumentResolver;
import org.springframework.web.method.support.ModelAndViewContainer;

/**
 * Resolves {@link CurrentUser}-annotated {@link UserContext} parameters from
 * the {@code X-User-Id} header, looking the user up in the DB.
 *
 * <p>This is the seam where real authentication will plug in later: swap the
 * header read for a session/JWT lookup and nothing else changes.
 */
@Component
public class UserContextArgumentResolver implements HandlerMethodArgumentResolver {

    public static final String USER_ID_HEADER = "x-user-id";

    private final UserDao userDao;

    public UserContextArgumentResolver(UserDao userDao) {
        this.userDao = userDao;
    }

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
        final Long userId;
        try {
            userId = Long.parseLong(header.trim());
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("Invalid " + USER_ID_HEADER + " header: " + header);
        }
        User user = userDao.getById(userId);
        userDao.touchLastActive(user.getId());
        return new UserContext(user.getId(), user.getPhone(), user.getDisplayName());
    }
}