package com.wi.app.ai

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

data class ByokSettings(
    val cloudLlm: String = "ANTHROPIC",
    val apiKey: String = "",
    val verified: Boolean = false,
    val verifiedAt: Long? = null,
) {
    val configured: Boolean get() = apiKey.isNotBlank()
}

/** Keystore-backed storage for the user's cloud credential.
 *
 * The key never enters Room, BuildConfig, local.properties, or logs. Python
 * receives it only while an inference or verification call is in flight.
 */
class ByokStore(context: Context) {
    private val preferences = EncryptedSharedPreferences.create(
        context,
        FILE_NAME,
        MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    fun load(): ByokSettings = ByokSettings(
        cloudLlm = preferences.getString(PROVIDER, "ANTHROPIC") ?: "ANTHROPIC",
        apiKey = preferences.getString(API_KEY, "") ?: "",
        verified = preferences.getBoolean(VERIFIED, false),
        verifiedAt = preferences.getLong(VERIFIED_AT, 0L).takeIf { it > 0L },
    )

    fun saveVerified(cloudLlm: String, apiKey: String) {
        preferences.edit()
            .putString(PROVIDER, cloudLlm.uppercase())
            .putString(API_KEY, apiKey)
            .putBoolean(VERIFIED, true)
            .putLong(VERIFIED_AT, System.currentTimeMillis())
            .apply()
    }

    fun clear() {
        preferences.edit().clear().apply()
    }

    private companion object {
        const val FILE_NAME = "wi_byok_credentials"
        const val PROVIDER = "cloud_llm"
        const val API_KEY = "api_key"
        const val VERIFIED = "verified"
        const val VERIFIED_AT = "verified_at"
    }
}
