package com.opensky.mobile

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.media.projection.MediaProjectionManager
import android.provider.Settings
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import app.tauri.annotation.ActivityCallback
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.TauriPlugin
import androidx.activity.result.ActivityResult
import app.tauri.plugin.Channel
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import androidx.documentfile.provider.DocumentFile
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import java.util.concurrent.Executors
import java.io.ByteArrayOutputStream
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

@InvokeArg
class ScreenShareArgs { lateinit var onFrame: Channel }

@InvokeArg
class GestureArgs {
    var x: Float = 0f
    var y: Float = 0f
    var x2: Float = 0f
    var y2: Float = 0f
    var durationMs: Long = 450
}

@InvokeArg
class TextArgs { var text: String = "" }

@InvokeArg
class DirectionArgs { var direction: String = "down" }

@InvokeArg
class PackageArgs { var packageName: String = "" }

@InvokeArg
class UrlArgs { var url: String = "" }

@InvokeArg
class SecretArgs { var name: String = ""; var value: String = "" }

@InvokeArg
class WorkspacePathArgs { var path: String = "" }

@InvokeArg
class WorkspaceSearchArgs { var query: String = "" }

@InvokeArg
class WorkspaceWriteArgs { var path: String = ""; var content: String = "" }

@InvokeArg
class WorkspaceToggleArgs { var enabled: Boolean = false }

@TauriPlugin
class PhoneAgentPlugin(private val activity: Activity) : Plugin(activity) {
    @Volatile private var frameChannel: Channel? = null
    @Volatile private var framePending = false
    @Volatile private var workspaceWriteEnabled = false
    private val workspaceIo = Executors.newSingleThreadExecutor()
    private val frameListener: (String) -> Unit = { jpeg ->
        val channel = frameChannel
        if (channel != null && !framePending) {
            framePending = true
            val out = JSObject().apply {
                put("jpegBase64", jpeg)
                put("capturedAt", System.currentTimeMillis())
            }
            try { channel.send(out) } catch (_: Exception) { framePending = false }
        }
    }

    @Command
    fun screenStart(invoke: Invoke) {
        // Android's native MediaProjection consent is mandatory for each new
        // capture session. Accessibility masks password fields before pixels
        // leave the device. Reuse an already-consented active session when the
        // WebView reconnects, without displaying a second consent dialog.
        val args = invoke.parseArgs(ScreenShareArgs::class.java)
        frameChannel = args.onFrame
        framePending = false
        if (ScreenCaptureService.isActive) {
            ScreenCaptureService.listeners.add(frameListener)
            ScreenCaptureService.latestFrame?.let { frameListener(it) }
            invoke.resolve()
            return
        }
        val manager = activity.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        startActivityForResult(invoke, manager.createScreenCaptureIntent(), "screenPermissionResult")
    }

    @ActivityCallback
    private fun screenPermissionResult(invoke: Invoke, result: ActivityResult) {
        if (result.resultCode != Activity.RESULT_OK || result.data == null) {
            frameChannel = null
            framePending = false
            invoke.reject("Screen sharing was cancelled")
            return
        }
        ScreenCaptureService.listeners.add(frameListener)
        val serviceIntent = Intent(activity, ScreenCaptureService::class.java).apply {
            putExtra(ScreenCaptureService.EXTRA_RESULT, result.resultCode)
            putExtra(ScreenCaptureService.EXTRA_DATA, result.data)
        }
        try {
            if (android.os.Build.VERSION.SDK_INT >= 26) activity.startForegroundService(serviceIntent)
            else activity.startService(serviceIntent)
            invoke.resolve()
        } catch (e: Exception) {
            ScreenCaptureService.listeners.remove(frameListener)
            frameChannel = null
            framePending = false
            activity.stopService(Intent(activity, ScreenCaptureService::class.java))
            invoke.reject("Could not start screen sharing: ${e.javaClass.simpleName}")
        }
    }

    @Command
    fun screenStop(invoke: Invoke) {
        ScreenCaptureService.listeners.remove(frameListener)
        frameChannel = null
        framePending = false
        activity.stopService(Intent(activity, ScreenCaptureService::class.java))
        invoke.resolve()
    }

    @Command
    fun screenFrameAck(invoke: Invoke) {
        framePending = false
        invoke.resolve()
    }

    @Command
    fun screenSnapshot(invoke: Invoke) {
        val out = JSObject()
        out.put("jpegBase64", ScreenCaptureService.latestFrame ?: "")
        out.put("capturedAt", System.currentTimeMillis())
        invoke.resolve(out)
    }

    @Command
    fun screenStatus(invoke: Invoke) {
        invoke.resolve(JSObject().apply {
            put("active", ScreenCaptureService.isActive)
            put("error", ScreenCaptureService.lastError ?: "")
        })
    }

    @Command
    fun accessibilityStatus(invoke: Invoke) {
        val service = PhoneAccessibilityService.instance
        val out = JSObject().apply {
            // Distinguish the user's enabled Accessibility service from whether
            // Android currently exposes a window tree for password masking.
            put("enabled", service != null)
            put("privacyReady", service?.canMaskSensitiveFields() == true)
            put("settingsAction", Settings.ACTION_ACCESSIBILITY_SETTINGS)
        }
        invoke.resolve(out)
    }

    @Command
    fun accessibilitySettings(invoke: Invoke) {
        activity.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        invoke.resolve()
    }

    @Command
    fun phoneTap(invoke: Invoke) = runGesture(invoke, false)
    @Command
    fun phoneLongPress(invoke: Invoke) = runGesture(invoke, true)

    private fun runGesture(invoke: Invoke, long: Boolean) {
        val a = invoke.parseArgs(GestureArgs::class.java)
        if (!valid(a.x, a.y) || (long && a.durationMs !in 500..1800)) {
            invoke.reject("Invalid screen coordinates or gesture duration")
            return
        }
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable OpenSky in Android Accessibility settings first")
        val accepted = service.gesture(listOf(a.x to a.y), if (long) a.durationMs else 70) { ok ->
            if (ok) invoke.resolve() else invoke.reject("Android did not complete the gesture")
        }
        if (!accepted) invoke.reject("Android rejected the gesture")
    }

    @Command
    fun phoneSwipe(invoke: Invoke) {
        val a = invoke.parseArgs(GestureArgs::class.java)
        if (!valid(a.x, a.y) || !valid(a.x2, a.y2)) return invoke.reject("Invalid screen coordinates")
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable OpenSky in Android Accessibility settings first")
        val accepted = service.gesture(listOf(a.x to a.y, a.x2 to a.y2), a.durationMs) { ok ->
            if (ok) invoke.resolve() else invoke.reject("Android did not complete the swipe")
        }
        if (!accepted) invoke.reject("Android rejected the swipe")
    }

    @Command
    fun phoneScroll(invoke: Invoke) {
        val a = invoke.parseArgs(DirectionArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable OpenSky in Android Accessibility settings first")
        if (service.scroll(a.direction)) invoke.resolve() else invoke.reject("No scrollable view accepted the action")
    }

    @Command
    fun phoneSetText(invoke: Invoke) {
        val a = invoke.parseArgs(TextArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable OpenSky in Android Accessibility settings first")
        if (service.setFocusedText(a.text)) invoke.resolve() else invoke.reject("No editable field is focused")
    }

    @Command
    fun phoneBack(invoke: Invoke) {
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable OpenSky in Android Accessibility settings first")
        if (service.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK)) invoke.resolve()
        else invoke.reject("Android did not accept Back")
    }

    @Command
    fun phoneListApps(invoke: Invoke) {
        try {
            val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val apps = activity.packageManager.queryIntentActivities(launcher, 0)
                .mapNotNull { info ->
                    val packageName = info.activityInfo?.packageName ?: return@mapNotNull null
                    val label = runCatching { info.loadLabel(activity.packageManager).toString() }
                        .getOrDefault(packageName)
                    packageName to label
                }
                .distinctBy { it.first }
                .sortedBy { it.second.lowercase() }
            val result = JSONArray()
            apps.forEach { (packageName, label) ->
                result.put(JSONObject().put("name", label).put("packageName", packageName))
            }
            invoke.resolve(JSObject().apply { put("apps", result) })
        } catch (_: Exception) {
            invoke.reject("Android could not list launchable apps")
        }
    }

    @Command
    fun phoneOpenApp(invoke: Invoke) {
        val a = invoke.parseArgs(PackageArgs::class.java)
        if (a.packageName.isBlank() || a.packageName.length > 255) {
            return invoke.reject("Invalid Android package name")
        }
        // Launching an app is an ordinary Android activity action; it must not
        // depend on Accessibility, which is needed only for screen interaction.
        val launch = runCatching { activity.packageManager.getLaunchIntentForPackage(a.packageName) }.getOrNull()
            ?: return invoke.reject("App not found or could not be opened")
        try {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            activity.startActivity(launch)
            invoke.resolve()
        } catch (_: Exception) {
            invoke.reject("App not found or could not be opened")
        }
    }

    @Command
    fun phoneOpenUrl(invoke: Invoke) {
        val a = invoke.parseArgs(UrlArgs::class.java)
        val uri = runCatching { Uri.parse(a.url) }.getOrNull()
            ?: return invoke.reject("Invalid URL")
        if (a.url.length > 2048 || uri.scheme !in setOf("https", "http") || uri.host.isNullOrBlank() || uri.userInfo != null) {
            return invoke.reject("Only valid HTTP(S) URLs can be opened")
        }
        try {
            activity.startActivity(Intent(Intent.ACTION_VIEW, uri))
            invoke.resolve()
        } catch (_: Exception) {
            invoke.reject("Android could not open that URL")
        }
    }



    @Command
    fun workspacePick(invoke: Invoke) {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        startActivityForResult(invoke, intent, "workspaceTreeResult")
    }

    @ActivityCallback
    private fun workspaceTreeResult(invoke: Invoke, result: ActivityResult) {
        val uri = result.data?.data
        if (result.resultCode != Activity.RESULT_OK || uri == null) {
            invoke.reject("Workspace folder selection was cancelled")
            return
        }
        try {
            val flags = result.data?.flags ?: 0
            activity.contentResolver.takePersistableUriPermission(
                uri,
                flags and (Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            )
            activity.getSharedPreferences(WORKSPACE_PREFS, Context.MODE_PRIVATE).edit()
                .putString(WORKSPACE_TREE, uri.toString()).apply()
            workspaceWriteEnabled = false
            invoke.resolve(JSObject().apply { put("selected", true) })
        } catch (_: Exception) {
            invoke.reject("Android could not retain access to that folder")
        }
    }

    @Command
    fun workspaceStatus(invoke: Invoke) {
        val root = workspaceRoot()
        invoke.resolve(JSObject().apply {
            put("selected", root?.exists() == true)
            put("name", root?.name ?: "")
            put("writeEnabled", workspaceWriteEnabled)
        })
    }

    @Command
    fun workspaceSetWriteEnabled(invoke: Invoke) {
        val args = invoke.parseArgs(WorkspaceToggleArgs::class.java)
        if (args.enabled && workspaceRoot()?.canWrite() != true) return invoke.reject("Choose a writable workspace folder first")
        workspaceWriteEnabled = args.enabled
        invoke.resolve(JSObject().apply { put("writeEnabled", workspaceWriteEnabled) })
    }

    @Command
    fun workspaceList(invoke: Invoke) {
        val args = invoke.parseArgs(WorkspacePathArgs::class.java)
        workspaceIo.execute {
            try {
                val directory = resolveWorkspace(args.path) ?: return@execute invoke.reject("Workspace folder or path not found")
                if (!directory.isDirectory) return@execute invoke.reject("Workspace path is not a folder")
                val results = JSONArray()
                var count = 0
                fun walk(folder: DocumentFile, prefix: String, depth: Int) {
                    if (depth > 4 || count >= 200) return
                    val children = runCatching { folder.listFiles() }.getOrDefault(emptyArray())
                    for (child in children) {
                        if (count >= 200) break
                        val name = child.name ?: continue
                        if (name.startsWith(".")) continue
                        val path = if (prefix.isEmpty()) name else prefix + "/" + name
                        results.put(JSONObject().put("path", path).put("name", name)
                            .put("directory", child.isDirectory).put("size", child.length()).put("mimeType", child.type ?: ""))
                        count++
                        if (child.isDirectory) walk(child, path, depth + 1)
                    }
                }
                walk(directory, args.path.trim('/'), 0)
                invoke.resolve(JSObject().apply { put("files", results); put("truncated", count >= 200) })
            } catch (_: Exception) {
                invoke.reject("Android could not list the workspace folder")
            }
        }
    }

    @Command
    fun workspaceSearch(invoke: Invoke) {
        val args = invoke.parseArgs(WorkspaceSearchArgs::class.java)
        workspaceIo.execute {
            try {
                val query = args.query.trim().lowercase()
                if (query.isEmpty() || query.length > 200) return@execute invoke.reject("Search query is invalid")
                val root = workspaceRoot() ?: return@execute invoke.reject("Choose a workspace folder first")
                val results = JSONArray()
                var visited = 0
                var totalBytes = 0L
                fun walk(folder: DocumentFile, prefix: String, depth: Int) {
                    if (depth > 4 || visited >= 200 || results.length() >= 30 || totalBytes >= 3000000L) return
                    for (child in runCatching { folder.listFiles() }.getOrDefault(emptyArray())) {
                        if (visited >= 200 || results.length() >= 30 || totalBytes >= 3000000L) break
                        val name = child.name ?: continue
                        if (name.startsWith(".")) continue
                        val path = if (prefix.isEmpty()) name else prefix + "/" + name
                        if (child.isDirectory) {
                            walk(child, path, depth + 1)
                        } else if (isWorkspaceTextFile(name)) {
                            visited++
                            val bytes = readWorkspaceBytes(child.uri, 262144) ?: continue
                            totalBytes += bytes.size
                            val text = String(bytes, Charsets.UTF_8)
                            val index = text.indexOf(query, ignoreCase = true)
                            if (index >= 0) {
                                val from = (index - 100).coerceAtLeast(0)
                                val to = (index + query.length + 180).coerceAtMost(text.length)
                                results.put(JSONObject().put("path", path).put("snippet", text.substring(from, to)))
                            }
                        }
                    }
                }
                walk(root, "", 0)
                invoke.resolve(JSObject().apply { put("matches", results); put("filesScanned", visited) })
            } catch (_: Exception) {
                invoke.reject("Android could not search the workspace")
            }
        }
    }

    @Command
    fun workspaceRead(invoke: Invoke) {
        val args = invoke.parseArgs(WorkspacePathArgs::class.java)
        workspaceIo.execute {
            try {
                val file = resolveWorkspace(args.path) ?: return@execute invoke.reject("Workspace file not found")
                if (file.isDirectory || !isWorkspaceTextFile(file.name ?: "") || file.length() > MAX_WORKSPACE_FILE) {
                    return@execute invoke.reject("Only supported text files up to 1 MB can be read")
                }
                val bytes = readWorkspaceBytes(file.uri, MAX_WORKSPACE_FILE)
                    ?: return@execute invoke.reject("Android could not read this file or it exceeds the 1 MB limit")
                invoke.resolve(JSObject().apply {
                    put("path", args.path)
                    put("text", String(bytes, Charsets.UTF_8))
                    put("bytes", bytes.size)
                })
            } catch (_: Exception) {
                invoke.reject("Android could not read this file")
            }
        }
    }

    @Command
    fun workspaceWrite(invoke: Invoke) {
        val args = invoke.parseArgs(WorkspaceWriteArgs::class.java)
        workspaceIo.execute {
            try {
                if (!workspaceWriteEnabled) return@execute invoke.reject("Workspace writes are disabled. Enable them from the folder control in OpenSky first.")
                if (args.path.length > 1024 || args.content.length > MAX_WORKSPACE_FILE) return@execute invoke.reject("File is too large or path is invalid")
                val fileBytes = args.content.toByteArray(Charsets.UTF_8)
                if (fileBytes.size > MAX_WORKSPACE_FILE) return@execute invoke.reject("File is too large")
                val parts = workspaceParts(args.path) ?: return@execute invoke.reject("Workspace path is invalid")
                if (parts.isEmpty()) return@execute invoke.reject("A file name is required")
                val fileName = parts.last()
                if (!isWorkspaceTextFile(fileName)) return@execute invoke.reject("Only supported text/code files can be written")
                val parentPath = parts.dropLast(1).joinToString("/")
                val parent = resolveWorkspace(parentPath) ?: return@execute invoke.reject("Workspace parent folder not found")
                if (!parent.isDirectory || !parent.canWrite()) return@execute invoke.reject("Workspace parent folder is read-only")
                if (!workspaceWriteEnabled) return@execute invoke.reject("Workspace writes were disabled before the file could be saved")
                val existing = parent.findFile(fileName)
                val target = when {
                    existing == null -> parent.createFile(mimeForWorkspaceFile(fileName), fileName)
                    existing.isDirectory -> null
                    existing.canWrite() -> existing
                    else -> null
                } ?: return@execute invoke.reject("Android could not create or update this file")
                activity.contentResolver.openOutputStream(target.uri, "wt")?.use {
                    it.write(fileBytes)
                    it.flush()
                } ?: return@execute invoke.reject("Android could not open this file for writing")
                invoke.resolve(JSObject().apply { put("path", args.path); put("bytes", fileBytes.size) })
            } catch (_: Exception) {
                invoke.reject("Android could not write this file")
            }
        }
    }

    private fun readWorkspaceBytes(uri: Uri, limit: Int): ByteArray? {
        return try {
            activity.contentResolver.openInputStream(uri)?.use { input ->
                val output = ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                var total = 0
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    total += count
                    if (total > limit) return null
                    output.write(buffer, 0, count)
                }
                output.toByteArray()
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun workspaceRoot(): DocumentFile? {
        val raw = activity.getSharedPreferences(WORKSPACE_PREFS, Context.MODE_PRIVATE).getString(WORKSPACE_TREE, null) ?: return null
        return runCatching { DocumentFile.fromTreeUri(activity, Uri.parse(raw)) }.getOrNull()
    }

    private fun workspaceParts(path: String): List<String>? {
        if (path.length > 1024 || path.startsWith("/") || path.contains(92.toChar())) return null
        if (path.isEmpty()) return emptyList()
        val parts = path.split('/')
        if (parts.any { it.isBlank() || it == "." || it == ".." || it.length > 255 }) return null
        return parts
    }

    private fun resolveWorkspace(path: String): DocumentFile? {
        var current = workspaceRoot() ?: return null
        for (part in workspaceParts(path) ?: return null) {
            current = current.findFile(part) ?: return null
        }
        return current
    }

    private fun isWorkspaceTextFile(name: String): Boolean {
        val lower = name.lowercase()
        if (listOf("secret", "credential", "password", "token", "private", "service-account", "id_rsa", "id_ed25519").any { lower.contains(it) }) return false
        if (listOf(".pem", ".key", ".p12", ".pfx", ".keystore").any { lower.endsWith(it) }) return false
        val extension = name.substringAfterLast('.', "").lowercase()
        return extension in setOf("md", "txt", "json", "js", "jsx", "ts", "tsx", "kt", "java", "py", "html", "css", "xml", "yml", "yaml", "toml", "rs", "sh", "sql", "gradle", "properties", "c", "h", "cpp", "go", "swift", "rb", "php", "vue", "svelte")
    }

    private fun mimeForWorkspaceFile(name: String): String =
        if (name.endsWith(".json", true)) "application/json" else "text/plain"

    @Command
    fun secureSet(invoke: Invoke) {
        val a = invoke.parseArgs(SecretArgs::class.java)
        if (!validSecretName(a.name) || a.value.length > 16384) return invoke.reject("Invalid secret")
        try {
            if (a.value.isEmpty()) {
                activity.getSharedPreferences(SECRET_PREFS, Context.MODE_PRIVATE).edit().remove(a.name).apply()
            } else {
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                cipher.init(Cipher.ENCRYPT_MODE, secretKey())
                val encrypted = cipher.doFinal(a.value.toByteArray(Charsets.UTF_8))
                val payload = cipher.iv + encrypted
                activity.getSharedPreferences(SECRET_PREFS, Context.MODE_PRIVATE).edit()
                    .putString(a.name, Base64.encodeToString(payload, Base64.NO_WRAP)).apply()
            }
            invoke.resolve()
        } catch (_: Exception) {
            invoke.reject("Android secure storage is unavailable")
        }
    }

    @Command
    fun secureGet(invoke: Invoke) {
        val a = invoke.parseArgs(SecretArgs::class.java)
        if (!validSecretName(a.name)) return invoke.reject("Invalid secret name")
        try {
            val encoded = activity.getSharedPreferences(SECRET_PREFS, Context.MODE_PRIVATE).getString(a.name, null)
            val value = if (encoded.isNullOrEmpty()) "" else {
                val payload = Base64.decode(encoded, Base64.NO_WRAP)
                if (payload.size <= 12) throw IllegalStateException("Invalid encrypted value")
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, payload.copyOfRange(0, 12)))
                String(cipher.doFinal(payload.copyOfRange(12, payload.size)), Charsets.UTF_8)
            }
            invoke.resolve(JSObject().apply { put("value", value) })
        } catch (_: Exception) {
            invoke.reject("Stored secret could not be decrypted; please re-enter it")
        }
    }

    @Command
    fun secureDelete(invoke: Invoke) {
        val a = invoke.parseArgs(SecretArgs::class.java)
        if (!validSecretName(a.name)) return invoke.reject("Invalid secret name")
        activity.getSharedPreferences(SECRET_PREFS, Context.MODE_PRIVATE).edit().remove(a.name).apply()
        invoke.resolve()
    }

    private fun validSecretName(name: String): Boolean =
        name in setOf("link.key", "link.cloudKey", "link.nvidia", "link.openrouter", "link.google", "link.claude", "link.openai", "pc.keys")

    private fun secretKey(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(SECRET_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                SECRET_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    override fun onDestroy() {
        ScreenCaptureService.listeners.remove(frameListener)
        frameChannel = null
        framePending = false
        workspaceIo.shutdownNow()
        activity.stopService(Intent(activity, ScreenCaptureService::class.java))
        super.onDestroy()
    }

    private companion object {
        const val SECRET_ALIAS = "com.opensky.mobile.secret-key.v1"
        const val SECRET_PREFS = "ultron_encrypted_secrets"
        const val WORKSPACE_PREFS = "ultron_workspace"
        const val WORKSPACE_TREE = "tree_uri"
        const val MAX_WORKSPACE_FILE = 1_048_576
    }

    private fun valid(x: Float, y: Float): Boolean =
        x.isFinite() && y.isFinite() && x in 0f..1f && y in 0f..1f
}
