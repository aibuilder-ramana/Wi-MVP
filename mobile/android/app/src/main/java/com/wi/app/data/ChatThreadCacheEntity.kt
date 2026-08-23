package com.wi.app.data

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "chat_thread_cache")
data class ChatThreadCacheEntity(
    @PrimaryKey val id: Long,
    val kind: String,
    val title: String?,
    val createdBy: Long,
    val acceptedMembers: Long,
    val lastMessageBody: String? = null,
    val updatedAt: Long = System.currentTimeMillis(),
    // For optimistic direct chats: store invitee name/phone locally so UI shows instantly
    val inviteeName: String? = null,
    val inviteePhone: String? = null,
)

@Entity(tableName = "chat_message_cache")
data class ChatMessageCacheEntity(
    @PrimaryKey(autoGenerate = true) val localId: Long = 0,
    val threadId: Long,
    val senderId: Long,
    val body: String,
    val sentAt: Long,
    val pending: Boolean = false,
)
