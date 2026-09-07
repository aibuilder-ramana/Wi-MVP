package com.wi.app.auth

import android.content.Context
import android.content.Intent
import android.util.Log
import com.google.android.gms.auth.GoogleAuthException
import com.google.android.gms.auth.GoogleAuthUtil
import com.google.android.gms.auth.UserRecoverableAuthException
import com.google.android.gms.auth.api.signin.GoogleSignIn
import com.google.android.gms.auth.api.signin.GoogleSignInAccount
import com.google.android.gms.auth.api.signin.GoogleSignInOptions
import com.google.android.gms.auth.api.signin.GoogleSignInStatusCodes
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.Scope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException

/**
 * On-device OAuth per gmail-calendar-android-production-plan.md §4.
 * Requests gmail.readonly + calendar.events.readonly via Play Services.
 * Tokens are auto-refreshed by Play Services, stored in GoogleSignInAccount.
 */
object GoogleAuthManager {

    private val gmailScope = Scope("https://www.googleapis.com/auth/gmail.readonly")
    private val calendarScope = Scope("https://www.googleapis.com/auth/calendar.events.readonly")

    fun getSignInIntent(context: Context): Intent {
        val gso = GoogleSignInOptions.Builder(GoogleSignInOptions.DEFAULT_SIGN_IN)
            .requestEmail()
            .requestScopes(gmailScope, calendarScope)
            .build()
        return GoogleSignIn.getClient(context, gso).signInIntent
    }

    fun getLastAccount(context: Context): GoogleSignInAccount? =
        GoogleSignIn.getLastSignedInAccount(context)

    /**
     * The sign-in launcher's ActivityResultContract only ever hands back a resultCode (OK vs.
     * not-OK) — that alone can't tell "user tapped Cancel" apart from a real configuration
     * problem (e.g. this app's package name + signing certificate isn't registered as an OAuth
     * Android client in Google Cloud Console, which fails near-instantly with DEVELOPER_ERROR
     * and never even shows the account picker). Actually parsing the result via
     * GoogleSignIn.getSignedInAccountFromIntent surfaces the real ApiException status instead of
     * silently treating every non-OK result as a plain decline.
     */
    fun resultToOutcome(data: Intent?): SignInOutcome {
        return try {
            GoogleSignIn.getSignedInAccountFromIntent(data).getResult(ApiException::class.java)
            SignInOutcome.Success
        } catch (e: ApiException) {
            val reason = GoogleSignInStatusCodes.getStatusCodeString(e.statusCode)
            Log.e("GoogleAuth", "Sign-in failed: $reason (code ${e.statusCode})", e)
            SignInOutcome.Failure(reason)
        }
    }

    sealed class SignInOutcome {
        object Success : SignInOutcome()
        data class Failure(val reason: String) : SignInOutcome()
    }

    fun hasGmailAndCalendar(context: Context): Boolean {
        val acc = getLastAccount(context) ?: return false
        return GoogleSignIn.hasPermissions(acc, gmailScope, calendarScope)
    }

    /**
     * A real OAuth2 access token scoped to gmail.readonly + calendar.events.readonly,
     * fetched (and silently refreshed) via GoogleAuthUtil against the signed-in account.
     * Requires consent already granted through [getSignInIntent]. Does blocking I/O —
     * always called from a coroutine.
     */
    suspend fun getAccessToken(context: Context): String? = withContext(Dispatchers.IO) {
        val account = getLastAccount(context)?.account ?: return@withContext null
        val scopeString = "oauth2:${gmailScope.scopeUri} ${calendarScope.scopeUri}"
        try {
            GoogleAuthUtil.getToken(context, account, scopeString)
        } catch (e: UserRecoverableAuthException) {
            // Consent needs to be re-granted via getSignInIntent(); MVP just skips this sync.
            Log.w("GoogleAuth", "Access token needs user consent", e)
            null
        } catch (e: GoogleAuthException) {
            Log.w("GoogleAuth", "Access token fetch failed", e)
            null
        } catch (e: IOException) {
            Log.w("GoogleAuth", "Access token fetch failed (network)", e)
            null
        }
    }
}
