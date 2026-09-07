package com.wi.app.data

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

// DB_FILE_NAME must stay in sync with what ai/PythonBridge.kt hands to
// wi_agent.vector_store.connect() — both Room and sqlite-vec open the same
// on-device file (see storage/schema.sql and CRITERIA.md §4/§5).
const val DB_FILE_NAME = "wi.db"

@Database(
    entities = [UserProfileEntity::class, ChatMessageEntity::class, CustomBriefEntity::class, ChatThreadCacheEntity::class, ChatMessageCacheEntity::class, ChatMemberCacheEntity::class, GmailMessageEntity::class, CalendarEventEntity::class, ImportedContactEntity::class],
    version = 10,
    exportSchema = false,
)
abstract class WiDatabase : RoomDatabase() {
    abstract fun userProfileDao(): UserProfileDao
    abstract fun chatMessageDao(): ChatMessageDao
    abstract fun customBriefDao(): CustomBriefDao
    abstract fun chatThreadCacheDao(): ChatThreadCacheDao
    abstract fun chatMessageCacheDao(): ChatMessageCacheDao
    abstract fun chatMemberCacheDao(): ChatMemberCacheDao
    abstract fun gmailMessageDao(): GmailMessageDao
    abstract fun calendarEventDao(): CalendarEventDao
    abstract fun importedContactDao(): ImportedContactDao

    companion object {
        @Volatile private var instance: WiDatabase? = null

        fun get(context: Context): WiDatabase =
            instance ?: synchronized(this) {
                instance ?: Room.databaseBuilder(
                    context.applicationContext,
                    WiDatabase::class.java,
                    DB_FILE_NAME,
                ).fallbackToDestructiveMigration().build().also { instance = it }
            }

        fun filePath(context: Context): String =
            context.getDatabasePath(DB_FILE_NAME).absolutePath
    }
}
