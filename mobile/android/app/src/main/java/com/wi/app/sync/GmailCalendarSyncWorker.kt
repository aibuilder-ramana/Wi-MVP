package com.wi.app.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.wi.app.auth.GoogleAuthManager
import com.wi.app.data.WiDatabase
import java.util.concurrent.TimeUnit

/**
 * Runs [GmailCalendarSync] once a day in the background, on-device, so Gmail/Calendar data
 * doesn't just go stale between app opens the way it did when the sync only ran once at
 * Personalize-Wi toggle-on time. Deliberately does NOT run if the user hasn't actually granted
 * Gmail/Calendar access — checked fresh every run via [GoogleAuthManager], not a cached flag,
 * since consent can be revoked independently of this worker's schedule.
 */
class GmailCalendarSyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        if (!GoogleAuthManager.hasGmailAndCalendar(applicationContext)) return Result.success()
        val db = WiDatabase.get(applicationContext)
        runCatching { GmailCalendarSync.syncGmail(applicationContext, db) }
        runCatching { GmailCalendarSync.syncCalendar(applicationContext, db) }
        return Result.success()
    }

    companion object {
        private const val WORK_NAME = "gmail_calendar_daily_sync"

        /** Idempotent — safe to call on every app launch. KEEP means an already-scheduled daily
         *  job isn't reset/duplicated by calling this again. */
        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<GmailCalendarSyncWorker>(1, TimeUnit.DAYS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}
