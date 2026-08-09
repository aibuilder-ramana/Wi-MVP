package com.wi.app.ai

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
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
    private val api: PyObject by lazy {
        Python.getInstance().getModule("wi_agent.api")
    }

    init {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context))
        }
    }

    suspend fun runBrief(briefKey: String, userName: String): String = withContext(Dispatchers.IO) {
        api.callAttr("run_brief", briefKey, userName).toString()
    }

    suspend fun runCustomBrief(
        name: String,
        instructions: String,
        sources: List<String>,
        cadence: String,
        userName: String,
    ): String = withContext(Dispatchers.IO) {
        api.callAttr(
            "run_custom_brief",
            name,
            instructions,
            sources.joinToString(","),
            cadence,
            userName,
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
