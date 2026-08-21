package com.wi.backend.user.controller;

import com.wi.backend.media.dto.MediaDtos.AttachMediaRequest;
import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import com.wi.backend.user.dto.UserDtos.RegisterUserRequest;
import com.wi.backend.user.dto.UserDtos.UserResponse;
import com.wi.backend.user.service.UserService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.List;

@RestController
@RequestMapping("/api/users")
public class UserController {

    private final UserService userService;

    public UserController(UserService userService) {
        this.userService = userService;
    }

    @PostMapping
    public UserResponse register(@RequestBody @Valid RegisterUserRequest request) {
        return userService.register(request);
    }

    /** Look up an existing user by id (used by the vibe server). */
    @GetMapping("/{userId}")
    public UserResponse byId(@PathVariable Long userId) {
        return userService.getById(userId);
    }

    /** Look up an existing user by phone (for invite / add flows). */
    @GetMapping("/by-phone/{phone}")
    public UserResponse byPhone(@PathVariable String phone) {
        return userService.getByPhone(phone);
    }

    /** Every registered user — the vibe server's "circle" for suggestions. */
    @GetMapping
    public List<UserResponse> all() {
        return userService.list();
    }

    /** Attach a profile photo (or other media) to the current user. */
    @PostMapping("/me/media")
    public MediaResponse attachMedia(@CurrentUser UserContext me,
                                     @RequestBody @Valid AttachMediaRequest request) {
        return userService.attachMedia(me.id(), request);
    }
}