package com.ultron.phone

import android.app.Activity
import android.content.Context
import android.content.Intent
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
import java.security.KeyStore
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

@TauriPlugin
class PhoneAgentPlugin(private val activity: Activity) : Plugin(activity) {
    private var frameChannel: Channel? = null
    private val frameListener: (String) -> Unit = { jpeg ->
        val out = JSObject().apply {
            put("jpegBase64", jpeg)
            put("capturedAt", System.currentTimeMillis())
        }
        frameChannel?.send(out)
    }

    @Command
    fun screenStart(invoke: Invoke) {
        if (ScreenCaptureService.isActive) return invoke.reject("Screen sharing is already active")
        val args = invoke.parseArgs(ScreenShareArgs::class.java)
        frameChannel = args.onFrame
        val manager = activity.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        startActivityForResult(invoke, manager.createScreenCaptureIntent(), "screenPermissionResult")
    }

    @ActivityCallback
    private fun screenPermissionResult(invoke: Invoke, result: ActivityResult) {
        if (result.resultCode != Activity.RESULT_OK || result.data == null) {
            frameChannel = null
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
            invoke.reject("Could not start screen sharing: ${e.javaClass.simpleName}")
        }
    }

    @Command
    fun screenStop(invoke: Invoke) {
        ScreenCaptureService.listeners.remove(frameListener)
        frameChannel = null
        activity.stopService(Intent(activity, ScreenCaptureService::class.java))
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
        invoke.resolve(JSObject().apply { put("active", ScreenCaptureService.isActive) })
    }

    @Command
    fun accessibilityStatus(invoke: Invoke) {
        val enabled = PhoneAccessibilityService.instance != null
        val out = JSObject().apply {
            put("enabled", enabled)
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
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        val accepted = service.gesture(listOf(a.x to a.y), if (long) a.durationMs else 70) { ok ->
            if (ok) invoke.resolve() else invoke.reject("Android did not complete the gesture")
        }
        if (!accepted) invoke.reject("Android rejected the gesture")
    }

    @Command
    fun phoneSwipe(invoke: Invoke) {
        val a = invoke.parseArgs(GestureArgs::class.java)
        if (!valid(a.x, a.y) || !valid(a.x2, a.y2)) return invoke.reject("Invalid screen coordinates")
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        val accepted = service.gesture(listOf(a.x to a.y, a.x2 to a.y2), a.durationMs) { ok ->
            if (ok) invoke.resolve() else invoke.reject("Android did not complete the swipe")
        }
        if (!accepted) invoke.reject("Android rejected the swipe")
    }

    @Command
    fun phoneScroll(invoke: Invoke) {
        val a = invoke.parseArgs(DirectionArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        if (service.scroll(a.direction)) invoke.resolve() else invoke.reject("No scrollable view accepted the action")
    }

    @Command
    fun phoneSetText(invoke: Invoke) {
        val a = invoke.parseArgs(TextArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        if (service.setFocusedText(a.text)) invoke.resolve() else invoke.reject("No editable field is focused")
    }

    @Command
    fun phoneBack(invoke: Invoke) {
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        if (service.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK)) invoke.resolve()
        else invoke.reject("Android did not accept Back")
    }

    @Command
    fun phoneOpenApp(invoke: Invoke) {
        val a = invoke.parseArgs(PackageArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        if (service.openApp(a.packageName)) invoke.resolve() else invoke.reject("App not found or could not be opened")
    }

    @Command
    fun phoneOpenUrl(invoke: Invoke) {
        val a = invoke.parseArgs(UrlArgs::class.java)
        val service = PhoneAccessibilityService.instance ?: return invoke.reject("Enable Ultron in Android Accessibility settings first")
        if (service.openUrl(a.url)) invoke.resolve() else invoke.reject("Only valid HTTP(S) URLs can be opened")
    }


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
        activity.stopService(Intent(activity, ScreenCaptureService::class.java))
        super.onDestroy()
    }

    private companion object {
        const val SECRET_ALIAS = "com.ultron.phone.secret-key.v1"
        const val SECRET_PREFS = "ultron_encrypted_secrets"
    }

    private fun valid(x: Float, y: Float): Boolean =
        x.isFinite() && y.isFinite() && x in 0f..1f && y in 0f..1f
}
