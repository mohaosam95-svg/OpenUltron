package com.opensky.mobile

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.Rect
import android.os.Bundle
import android.os.SystemClock
import android.content.Intent
import android.util.DisplayMetrics
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

/**
 * Phone actions are only available after the user explicitly enables OpenSky in
 * Android Accessibility settings. No hidden activation or arbitrary shell access.
 */
class PhoneAccessibilityService : AccessibilityService() {
    @Volatile private var passwordBounds: List<Rect> = emptyList()
    @Volatile private var privacyReady = false
    private var lastSensitiveRefreshAt = 0L

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        val force = event?.eventType == AccessibilityEvent.TYPE_VIEW_FOCUSED || event?.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED
        refreshSensitiveBounds(force)
    }

    override fun onInterrupt() {
        privacyReady = false
        passwordBounds = emptyList()
    }

    override fun onServiceConnected() {
        instance = this
        refreshSensitiveBounds(force = true)
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        privacyReady = false
        passwordBounds = emptyList()
        super.onDestroy()
    }

    /** Cache password-field bounds on the Accessibility callback thread. */
    private fun refreshSensitiveBounds(force: Boolean = false) {
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastSensitiveRefreshAt < 100L) return
        lastSensitiveRefreshAt = now
        val root = rootInActiveWindow ?: run {
            privacyReady = false
            passwordBounds = emptyList()
            return
        }
        val found = mutableListOf<Rect>()
        fun visit(node: AccessibilityNodeInfo, depth: Int) {
            if (depth > 20 || found.size >= 24) return
            if (node.isPassword && node.isVisibleToUser) {
                val bounds = Rect()
                node.getBoundsInScreen(bounds)
                if (!bounds.isEmpty) found.add(Rect(bounds))
            }
            for (i in 0 until node.childCount) {
                if (found.size >= 24) break
                val child = node.getChild(i) ?: continue
                visit(child, depth + 1)
                child.recycle()
            }
        }
        try {
            visit(root, 0)
        } finally {
            root.recycle()
        }
        passwordBounds = found
        privacyReady = true
    }

    /** Copies only cached bounds; safe for the screen-capture worker thread. */
    fun sensitiveBounds(): List<Rect> = passwordBounds.map { Rect(it) }
    fun canMaskSensitiveFields(): Boolean = privacyReady

    fun gesture(points: List<Pair<Float, Float>>, durationMs: Long, onResult: (Boolean) -> Unit): Boolean {
        if (points.isEmpty()) return false
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        (getSystemService(WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
        val path = Path().apply {
            moveTo(points.first().first * metrics.widthPixels, points.first().second * metrics.heightPixels)
            points.drop(1).forEach { lineTo(it.first * metrics.widthPixels, it.second * metrics.heightPixels) }
        }
        val stroke = GestureDescription.StrokeDescription(path, 0, durationMs.coerceIn(40L, 1800L))
        return dispatchGesture(
            GestureDescription.Builder().addStroke(stroke).build(),
            object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) { onResult(true) }
                override fun onCancelled(gestureDescription: GestureDescription?) { onResult(false) }
            },
            null
        )
    }

    fun openApp(packageName: String): Boolean {
        if (packageName.isBlank() || packageName.length > 255) return false
        val launch = runCatching { packageManager.getLaunchIntentForPackage(packageName) }.getOrNull() ?: return false
        return runCatching {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(launch)
            true
        }.getOrDefault(false)
    }

    fun setFocusedText(value: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val node = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        return try {
            if (node == null || node.isPassword) false else {
                val args = Bundle().apply {
                    putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value.take(8000))
                }
                node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
            }
        } finally {
            if (node !== root) node?.recycle()
            root.recycle()
        }
    }

    fun scroll(direction: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val action = when (direction) {
            "up" -> AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
            "down" -> AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
            else -> {
                root.recycle()
                return false
            }
        }
        fun findScrollable(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
            if (node.isScrollable) return AccessibilityNodeInfo.obtain(node)
            for (i in 0 until node.childCount) {
                val child = node.getChild(i) ?: continue
                val found = findScrollable(child)
                child.recycle()
                if (found != null) return found
            }
            return null
        }
        return try {
            val target = findScrollable(root) ?: root
            try {
                target.performAction(action)
            } finally {
                if (target !== root) target.recycle()
            }
        } finally {
            root.recycle()
        }
    }

    companion object {
        @Volatile var instance: PhoneAccessibilityService? = null
    }
}
