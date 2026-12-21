package com.ultron.phone

import android.app.Activity
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.WebView
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Channel
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import javax.net.ssl.HttpsURLConnection

@InvokeArg
class CloudArgs {
    var url: String = ""
    var key: String = ""
    var body: String = ""
    lateinit var onData: Channel
}

@InvokeArg
class OpenArgs {
    var page: String = ""
}

/**
 * Cloud-only inference bridge for providers that cannot be called from WebView.
 * Requests are HTTPS-only, host-allowlisted, do not follow redirects with a key,
 * and stream provider responses to the UI. No model is downloaded or run locally.
 */
@TauriPlugin
class BrainPlugin(private val activity: Activity) : Plugin(activity) {
    private val work = Executors.newCachedThreadPool()
    @Volatile private var activeConnection: HttpURLConnection? = null

    @Command
    fun cloud(invoke: Invoke) {
        val args = invoke.parseArgs(CloudArgs::class.java)
        val uri = Uri.parse(args.url)
        if (uri.scheme != "https" || uri.host !in CLOUDS || uri.path?.endsWith("/chat/completions") != true) {
            invoke.reject("This cloud endpoint is not allowed")
            return
        }
        if (args.key.isBlank() || args.key.length > 4096 || args.body.length > 2_000_000) {
            invoke.reject("Invalid cloud request")
            return
        }
        work.execute {
            var connection: HttpsURLConnection? = null
            try {
                connection = URL(args.url).openConnection() as HttpsURLConnection
                activeConnection = connection
                connection.instanceFollowRedirects = false
                connection.connectTimeout = 12_000
                connection.readTimeout = 45_000
                connection.requestMethod = "POST"
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.setRequestProperty("Authorization", "Bearer ${args.key}")
                connection.outputStream.use { it.write(args.body.toByteArray(Charsets.UTF_8)) }
                val status = connection.responseCode
                if (status !in 200..299) {
                    invoke.reject(status.toString())
                    return@execute
                }
                connection.inputStream.bufferedReader(Charsets.UTF_8).useLines { lines ->
                    lines.forEach { line ->
                        if (line.isNotEmpty()) args.onData.send(JSObject().apply { put("text", line) })
                    }
                }
                args.onData.send(JSObject().apply { put("end", true) })
                invoke.resolve()
            } catch (e: Exception) {
                invoke.reject(e.javaClass.simpleName)
            } finally {
                if (activeConnection === connection) activeConnection = null
                connection?.disconnect()
            }
        }
    }

    @Command
    fun aistop(invoke: Invoke) {
        activeConnection?.disconnect()
        activeConnection = null
        invoke.resolve()
    }

    @Command
    fun open(invoke: Invoke) {
        val page = invoke.parseArgs(OpenArgs::class.java).page
        val url = PAGES[page] ?: return invoke.reject("Unknown provider page")
        try {
            activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
            invoke.resolve()
        } catch (_: Exception) {
            invoke.reject("No browser is available")
        }
    }

    /** Read clipboard only after the user taps the explicit Paste control. */
    @Command
    fun paste(invoke: Invoke) {
        activity.runOnUiThread {
            val clip = (activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).primaryClip
            val out = JSObject()
            out.put("text", clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(activity)?.toString() ?: "")
            invoke.resolve(out)
        }
    }

    override fun onDestroy() {
        activeConnection?.disconnect()
        activeConnection = null
        work.shutdownNow()
        super.onDestroy()
    }

    private companion object {
        val CLOUDS = setOf("integrate.api.nvidia.com", "api.anthropic.com", "api.z.ai")
        val PAGES = mapOf(
            "openrouter" to "https://openrouter.ai/settings/keys",
            "nvidia" to "https://build.nvidia.com/settings/api-keys",
            "google" to "https://aistudio.google.com/apikey",
            "claude" to "https://platform.claude.com/settings/keys",
            "openai" to "https://platform.openai.com/api-keys",
        )
    }
}
