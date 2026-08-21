package com.wi.backend.user.service;

import com.wi.backend.media.dao.MediaDao;
import com.wi.backend.media.dto.MediaDtos.AttachMediaRequest;
import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import com.wi.backend.media.entity.Media;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.user.dto.UserDtos.RegisterUserRequest;
import com.wi.backend.user.dto.UserDtos.UserResponse;
import com.wi.backend.user.entity.User;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class UserService {

    private final UserDao userDao;
    private final MediaDao mediaDao;

    public UserService(UserDao userDao, MediaDao mediaDao) {
        this.userDao = userDao;
        this.mediaDao = mediaDao;
    }

    @Transactional
    public UserResponse register(RegisterUserRequest request) {
        User user = userDao.findByPhoneOrCreate(request.phone(), request.displayName());
        return toResponse(user);
    }

    @Transactional(readOnly = true)
    public UserResponse getByPhone(String phone) {
        return toResponse(userDao.getByPhone(phone));
    }

    @Transactional(readOnly = true)
    public UserResponse getById(Long userId) {
        return toResponse(userDao.getById(userId));
    }

    @Transactional(readOnly = true)
    public List<UserResponse> list() {
        return userDao.findAll().stream().map(this::toResponse).toList();
    }

    @Transactional
    public MediaResponse attachMedia(Long userId, AttachMediaRequest request) {
        User user = userDao.getById(userId);
        Media media = mediaDao.attachToUser(user.getId(), Media.Kind.valueOf(request.kind()),
                request.url(), request.contentType(), request.sizeBytes());
        return toMediaResponse(media);
    }

    private UserResponse toResponse(User user) {
        return new UserResponse(user.getId(), user.getPhone(), user.getDisplayName(),
                user.getCreatedAt(),
                mediaDao.listForUser(user.getId()).stream().map(this::toMediaResponse).toList());
    }

    private MediaResponse toMediaResponse(Media media) {
        return new MediaResponse(media.getId(), media.getKind().name(), media.getUrl(),
                media.getContentType(), media.getSizeBytes(), media.getCreatedAt());
    }
}