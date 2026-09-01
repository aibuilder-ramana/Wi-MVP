package com.wi.app.data

import androidx.room.Entity

@Entity(tableName = "chat_member_cache", primaryKeys = ["threadId", "userId"])
data class ChatMemberCacheEntity(
    val threadId: Long,
    val userId: Long,
    val displayName: String,
    val phone: String,
    val status: String,
    val canAddMembers: Boolean,
    val joinedAt: String,
    val lastActiveAt: String? = null,
)
