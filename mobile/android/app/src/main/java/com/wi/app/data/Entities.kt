package com.wi.app.data

import androidx.room.Entity
import androidx.room.PrimaryKey

// Mirrors storage/schema.sql — keep both in sync when either changes.

@Entity(tableName = "user_profile")
data class UserProfileEntity(
    @PrimaryKey val id: Int = 1, // enforced single row
    val firstName: String,
    val phoneNumber: String?,
    val onboardedAt: Long,
    val hasImported: Boolean,
)

@Entity(tableName = "chat_message")
data class ChatMessageEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val role: String, // "user" | "wi"
    val body: String,
    val briefKey: String?,
    val createdAt: Long,
)

@Entity(tableName = "custom_brief")
data class CustomBriefEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val label: String,
    val prompt: String,
    val sources: String, // comma-separated SOURCES chip labels
    val cadence: String,
    val createdAt: Long,
)
