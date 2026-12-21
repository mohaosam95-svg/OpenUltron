package com.ultron.phone

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Intent
import android.graphics.Path
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Phone actions are only available after the user explicitly enables Ultron in
 * Android Accessibility settings. No hidden activation or arbitrary shell access.
 */
class PhoneAccessibilityService : AccessibilityService() {
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    override fun onServiceConnected() { instance = this }
    override fun onDestroy() { if (instance === this) instance = null; super.onDestroy() }

    fun gesture(points: List<Pair<Float, Float>>, durationMs: Long): Boolean {
        if (points.isEmpty()) return false
        val metrics = resources.displayMetrics
        val path = Path().apply {
            moveTo(points.first().first * metrics.widthPixels, points.first().second * metrics.heightPixels)
            points.drop(1).forEach { lineTo(it.first * metrics.widthPixels, it.second * metrics.heightPixels) }
        }
        val done = CountDownLatch(1)
        var success = false
        val stroke = GestureDescription.StrokeDescription(path, 0, durationMs.coerceIn(40, 1800))
        val accepted = dispatchGesture(GestureDescription.Builder().addStroke(stroke).build(),
            object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) { success = true; done.countDown() }
                override fun onCancelled(gestureDescription: GestureDescription?) { done.countDown() }
            }, null)
        return accepted && done.await(2200, TimeUnit.MILLISECONDS) && success
    }

    fun setFocusedText(value: String): Boolean {
        val node = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return false
        return try {
            val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value.take(8000)) }
            node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
        } finally { node.recycle() }
    }

    fun scroll(direction: String): Boolean {
        val root = rootInActiveWindow ?: return false
        return try {
            val action = when (direction) {
                "up" -> AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                "down" -> AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
                else -> return false
            }
            root.performAction(action)
        } finally { root.recycle() }
    }

    fun openApp(packageName: String): Boolean {
        if (!packageName.matches(Regex("[A-Za-z0-9_.]{3,255}"))) return false
        val intent = packageManager.getLaunchIntentForPackage(packageName) ?: return false
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        startActivity(intent)
        return true
    }

    fun openUrl(raw: String): Boolean {
        val uri = runCatching { Uri.parse(raw) }.getOrNull() ?: return false
        if (uri.scheme !in setOf("https", "http") || uri.host.isNullOrBlank()) return false
        startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return true
    }

    companion object { @Volatile var instance: PhoneAccessibilityService? = null }
}
