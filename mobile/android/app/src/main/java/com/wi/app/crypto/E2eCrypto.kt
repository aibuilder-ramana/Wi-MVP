package com.wi.app.crypto

import android.content.Context
import android.content.SharedPreferences
import android.util.Base64
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.google.crypto.tink.BinaryKeysetReader
import com.google.crypto.tink.BinaryKeysetWriter
import com.google.crypto.tink.CleartextKeysetHandle
import com.google.crypto.tink.HybridDecrypt
import com.google.crypto.tink.HybridEncrypt
import com.google.crypto.tink.KeyTemplates
import com.google.crypto.tink.KeysetHandle
import com.google.crypto.tink.hybrid.HybridConfig
import java.io.ByteArrayOutputStream

/**
 * Phase 1 of E2E encryption for direct chats: a static long-term public-key (Tink hybrid
 * encryption, ECIES-based) keypair per user — not the full Signal Protocol (no forward secrecy,
 * no multi-device). The server only ever sees ciphertext + this device's public key; the private
 * key never leaves local storage. Scope is DIRECT threads only — a full Signal Protocol
 * implementation (forward secrecy, multi-device, groups) is the planned phase 2.
 *
 * A consequence worth remembering: only the RECIPIENT can decrypt a given ciphertext, so the
 * sender can never re-decrypt their own sent messages from server data alone (e.g. after a
 * reinstall) — callers must keep relying on the local Room cache for a user's own outgoing
 * messages, same as [decrypt] callers are expected to do.
 */
object E2eCrypto {
    private const val PREFS_NAME = "wi_e2e_keys"
    private const val KEY_PRIVATE_KEYSET = "private_keyset_b64"
    private const val HYBRID_TEMPLATE = "ECIES_P256_HKDF_HMAC_SHA256_AES128_GCM"

    @Volatile private var configRegistered = false

    private fun ensureConfigRegistered() {
        if (!configRegistered) {
            HybridConfig.register()
            configRegistered = true
        }
    }

    private fun securePrefs(context: Context): SharedPreferences {
        val masterKey = MasterKey.Builder(context.applicationContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        return EncryptedSharedPreferences.create(
            context.applicationContext,
            PREFS_NAME,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    private fun serialize(handle: KeysetHandle): String {
        val out = ByteArrayOutputStream()
        CleartextKeysetHandle.write(handle, BinaryKeysetWriter.withOutputStream(out))
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    }

    private fun deserialize(base64: String): KeysetHandle =
        CleartextKeysetHandle.read(BinaryKeysetReader.withBytes(Base64.decode(base64, Base64.NO_WRAP)))

    private fun privateKeysetHandle(context: Context): KeysetHandle? {
        val stored = securePrefs(context).getString(KEY_PRIVATE_KEYSET, null) ?: return null
        return runCatching { deserialize(stored) }.getOrNull()
    }

    /** Generates a keypair the first time this device is seen — safe/idempotent to call on every
     *  launch after that (a no-op once one already exists locally). Callers still need to upload
     *  [publicKeyBase64] themselves; this only guarantees a local keypair exists. */
    fun ensureKeypair(context: Context) {
        runCatching {
            ensureConfigRegistered()
            val prefs = securePrefs(context)
            if (prefs.getString(KEY_PRIVATE_KEYSET, null) != null) return
            val handle = KeysetHandle.generateNew(KeyTemplates.get(HYBRID_TEMPLATE))
            prefs.edit().putString(KEY_PRIVATE_KEYSET, serialize(handle)).apply()
        }
    }

    /** Null if no local keypair exists yet (e.g. [ensureKeypair] failed, or hasn't run). */
    fun publicKeyBase64(context: Context): String? = runCatching {
        ensureConfigRegistered()
        val private = privateKeysetHandle(context) ?: return null
        serialize(private.publicKeysetHandle)
    }.getOrNull()

    /** Encrypts [plaintext] to [recipientPublicKeyBase64]. Null on any failure (malformed key,
     *  Tink error) — callers should fall back to sending plaintext rather than block the message. */
    fun encrypt(plaintext: String, recipientPublicKeyBase64: String): String? = runCatching {
        ensureConfigRegistered()
        val publicHandle = deserialize(recipientPublicKeyBase64)
        val encryptor = publicHandle.getPrimitive(HybridEncrypt::class.java)
        val ciphertext = encryptor.encrypt(plaintext.toByteArray(Charsets.UTF_8), null)
        Base64.encodeToString(ciphertext, Base64.NO_WRAP)
    }.getOrNull()

    /** Null on any failure — no local keypair, wrong/foreign key, corrupted data, or (expected)
     *  trying to decrypt your own outgoing message, which only the recipient's key can open.
     *  Callers must fail soft (placeholder text), never crash, on a null result. */
    fun decrypt(context: Context, ciphertextBase64: String): String? = runCatching {
        ensureConfigRegistered()
        val private = privateKeysetHandle(context) ?: return null
        val decryptor = private.getPrimitive(HybridDecrypt::class.java)
        val plaintext = decryptor.decrypt(Base64.decode(ciphertextBase64, Base64.NO_WRAP), null)
        String(plaintext, Charsets.UTF_8)
    }.getOrNull()
}
