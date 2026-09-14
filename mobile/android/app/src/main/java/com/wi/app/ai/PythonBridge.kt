package com.wi.app.ai

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.wi.app.BuildConfig
import com.wi.app.data.WiDatabase
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * The Android app's only call surface into applications/wi_agent (see
 * CRITERIA.md §4). wi_agent runs in-process via Chaquopy — never as a
 * network service — so this class is a thin, synchronous-looking wrapper
 * that pushes the actual Python call onto Dispatchers.IO.
 */
class PythonBridge private constructor(context: Context) {

    private val dbPath = WiDatabase.filePath(context)
    private val byokStore = ByokStore(context)
    private val api: PyObject by lazy {
        Python.getInstance().getModule("wi_agent.api")
    }

    init {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context))
        }
        // Threads BuildConfig into wi_agent.llm_client.get_default_client(),
        // which otherwise only sees these via os.environ — and Chaquopy's
        // embedded interpreter has no such env vars to inherit. The control
        // plane fields carry hardwired non-empty defaults (see
        // app/build.gradle.kts, CRITERIA.md §4a) — every install of this app
        // asks the same paired desktop by default; WI_BRIDGE_URL stays
        // empty unless a developer opts into local-only relay testing via
        // local.properties.
        api.callAttr(
            "configure",
            BuildConfig.WI_BRIDGE_URL,
            BuildConfig.CONTROL_PLANE_URL,
            BuildConfig.CONTROL_PLANE_PAIR_ID,
            BuildConfig.CONTROL_PLANE_MOBILE_TOKEN,
        )
    }

    fun byokSettings(): ByokSettings = byokStore.load()

    suspend fun verifyAndSaveByok(cloudLlm: String, apiKey: String): Boolean = withContext(Dispatchers.IO) {
        val verified = api.callAttr("verify_byok", cloudLlm, apiKey).toBoolean()
        if (verified) byokStore.saveVerified(cloudLlm, apiKey)
        verified
    }

    fun clearByok() = byokStore.clear()

    suspend fun runBrief(briefKey: String, userName: String): String = withContext(Dispatchers.IO) {
        val settings = byokStore.load()
        api.callAttr("run_brief", briefKey, userName, settings.cloudLlm, settings.apiKey, settings.verified).toString()
    }

    suspend fun runCustomBrief(
        name: String,
        instructions: String,
        sources: List<String>,
        cadence: String,
        userName: String,
    ): String = withContext(Dispatchers.IO) {
        val settings = byokStore.load()
        api.callAttr(
            "run_custom_brief",
            name,
            instructions,
            sources.joinToString(","),
            cadence,
            userName,
            settings.cloudLlm,
            settings.apiKey,
            settings.verified,
        ).toString()
    }

    suspend fun runPrompt(prompt: String, userName: String): String = withContext(Dispatchers.IO) {
        val settings = byokStore.load()
        api.callAttr("run_prompt", prompt, userName, settings.cloudLlm, settings.apiKey, settings.verified).toString()
    }

    /**
     * Streaming counterpart to [runPrompt] — [onDelta] fires once per chunk
     * as the reply arrives (real per-token delivery over SSE when the
     * control-plane path is active; see wi_agent.api.run_prompt_streaming),
     * rather than only once when this function returns the final,
     * markdown-cleaned text. [onDelta] runs on the same background thread
     * as the Python call (Dispatchers.IO), which is safe to call directly
     * into `MutableStateFlow.update` — it's thread-safe by design.
     */
    suspend fun runPromptStreaming(prompt: String, userName: String, onDelta: (String) -> Unit): String =
        withContext(Dispatchers.IO) {
            val settings = byokStore.load()
            api.callAttr(
                "run_prompt_streaming",
                prompt,
                userName,
                StreamingDeltaCallback(onDelta),
                settings.cloudLlm,
                settings.apiKey,
                settings.verified,
            ).toString()
        }

    /** Reserved for the on-device RAG path once real import ingestion lands (docs/screens.md §7). */
    fun vectorDbPath(): String = dbPath

    companion object {
        @Volatile private var instance: PythonBridge? = null

        fun get(context: Context): PythonBridge =
            instance ?: synchronized(this) {
                instance ?: PythonBridge(context.applicationContext).also { instance = it }
            }
    }
}

/**
 * Handed to Python as a plain object, not a Kotlin function value — Chaquopy
 * exposes any Java/Kotlin object passed across the boundary as a callable-
 * attribute proxy, so wi_agent.api.run_prompt_streaming calls back into this
 * by name (`on_delta.onDelta(delta)`, see its docstring), once per chunk,
 * *before* the surrounding callAttr(...) itself returns.
 */
private class StreamingDeltaCallback(private val deltaHandler: (String) -> Unit) {
    fun onDelta(delta: String) {
        deltaHandler(delta)
    }
}
