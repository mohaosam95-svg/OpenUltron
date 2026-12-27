package com.opensky.mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.SystemClock
import android.util.Base64
import android.util.DisplayMetrics
import android.view.WindowManager
import java.io.ByteArrayOutputStream
import java.util.concurrent.CopyOnWriteArraySet
import kotlin.math.max
import kotlin.math.min

/**
 * User-consented screen capture. Android owns the consent dialog and the persistent
 * notification; stopping the service releases projection, display and image buffers.
 */
class ScreenCaptureService : Service() {
    private val liveFrameRateGate = LiveFrameRateGate()
    private var projection: MediaProjection? = null
    private var reader: ImageReader? = null
    private var display: VirtualDisplay? = null
    private var worker: HandlerThread? = null
    private var handler: Handler? = null
    private var lastSentAt = 0L
    private var sourceScreenWidth = 0
    private var sourceScreenHeight = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopCapture()
            lastError = null
            stopSelf()
            return START_NOT_STICKY
        }
        lastError = null
        val resultCode = intent?.getIntExtra(EXTRA_RESULT, 0) ?: 0
        val resultData = if (Build.VERSION.SDK_INT >= 33)
            intent?.getParcelableExtra(EXTRA_DATA, Intent::class.java)
        else @Suppress("DEPRECATION") (intent?.getParcelableExtra(EXTRA_DATA))
        if (resultCode != android.app.Activity.RESULT_OK || resultData == null) {
            lastError = "Android no devolvió una autorización válida para compartir pantalla"
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            createNotification()
            val manager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            projection = manager.getMediaProjection(resultCode, resultData)
            val metrics = DisplayMetrics()
            @Suppress("DEPRECATION")
            (getSystemService(Context.WINDOW_SERVICE) as WindowManager).defaultDisplay.getRealMetrics(metrics)
            sourceScreenWidth = metrics.widthPixels
            sourceScreenHeight = metrics.heightPixels
            val scale = min(1f, 1280f / max(metrics.widthPixels, metrics.heightPixels))
            val width = max(1, (metrics.widthPixels * scale).toInt())
            val height = max(1, (metrics.heightPixels * scale).toInt())
            worker = HandlerThread("ultron-screen-capture").also { it.start() }
            handler = Handler(worker!!.looper)
            reader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
            reader!!.setOnImageAvailableListener({ source ->
                val now = System.currentTimeMillis()
                if (now - lastSentAt < 160L) {
                    source.acquireLatestImage()?.close()
                    return@setOnImageAvailableListener
                }
                val image = source.acquireLatestImage() ?: return@setOnImageAvailableListener
                lastSentAt = now
                try { runCatching { publish(image) } } finally { image.close() }
            }, handler)
            projection!!.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() { stopCapture(); stopSelf() }
            }, handler)
            val createdDisplay = projection!!.createVirtualDisplay(
                "OpenSkyScreen", width, height, metrics.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader!!.surface, null, handler
            ) ?: throw IllegalStateException("Android could not create the virtual display")
            display = createdDisplay
            isActive = true
            return START_NOT_STICKY
        } catch (error: SecurityException) {
            stopCapture()
            lastError = error.message ?: "Android ha rechazado el permiso de captura de pantalla"
            stopSelf()
            return START_NOT_STICKY
        } catch (error: Exception) {
            stopCapture()
            lastError = error.message ?: error.javaClass.simpleName
            stopSelf()
            return START_NOT_STICKY
        }
    }

    private fun createNotification() {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(NotificationChannel(CHANNEL, "OpenSky screen sharing", NotificationManager.IMPORTANCE_LOW))
        }
        val stopIntent = Intent(this, ScreenCaptureService::class.java).setAction(ACTION_STOP)
        val stopPending = PendingIntent.getService(
            this, NOTIFICATION_ID, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        val notification = builder
            .setContentTitle("OpenSky is sharing your screen")
            .setContentText("Password fields reported by Android are masked. Stop sharing at any time.")
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(android.R.drawable.ic_media_pause, "Stop sharing", stopPending).build())
            .build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        else startForeground(NOTIFICATION_ID, notification)
    }

    private fun publish(image: Image) {
        // Bound live AI screen sharing to 10 FPS; acquireLatestImage drops stale frames.
        if (!liveFrameRateGate.shouldPublish(SystemClock.elapsedRealtimeNanos())) return
        val plane = image.planes.firstOrNull() ?: return
        val pixelStride = plane.pixelStride
        val rowStride = plane.rowStride
        val rowPadding = rowStride - pixelStride * image.width
        val paddedWidth = image.width + rowPadding / pixelStride
        val full = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        plane.buffer.rewind()
        full.copyPixelsFromBuffer(plane.buffer)
        val original = if (paddedWidth == image.width) full else Bitmap.createBitmap(full, 0, 0, image.width, image.height).also { full.recycle() }
        var working = original
        try {
            // Never send a synthetic black frame as proof of a working capture.
            // If Accessibility cannot currently inspect the active window, wait
            // for a fresh privacy snapshot instead of transmitting any pixels.
            if (!maskSensitiveRegions(original)) return
            var quality = 64
            while (true) {
                val out = ByteArrayOutputStream()
                working.compress(Bitmap.CompressFormat.JPEG, quality, out)
                val bytes = out.toByteArray()
                if (bytes.size <= MAX_JPEG_BYTES) {
                    val encoded = Base64.encodeToString(bytes, Base64.NO_WRAP)
                    latestFrame = encoded
                    listeners.forEach { listener -> runCatching { listener(encoded) } }
                    return
                }
                if (quality > 40) {
                    quality -= 8
                    continue
                }
                if (working.width <= 320 && working.height <= 320) return
                val scaled = Bitmap.createScaledBitmap(
                    working,
                    max(1, (working.width * 0.75f).toInt()),
                    max(1, (working.height * 0.75f).toInt()),
                    true
                )
                if (working !== original) working.recycle()
                working = scaled
                quality = 56
            }
        } finally {
            if (working !== original) working.recycle()
            original.recycle()
        }
    }

    private fun maskSensitiveRegions(bitmap: Bitmap): Boolean {
        val accessibility = PhoneAccessibilityService.instance
        if (accessibility == null || !accessibility.canMaskSensitiveFields() || sourceScreenWidth <= 0 || sourceScreenHeight <= 0) {
            // Fail closed without sending a black placeholder that looks like a
            // successful first frame. Capture resumes when the privacy snapshot is ready.
            return false
        }
        val bounds = accessibility.sensitiveBounds()
        if (bounds.isEmpty()) return true
        val canvas = Canvas(bitmap)
        val paint = Paint().apply { color = Color.BLACK; style = Paint.Style.FILL }
        bounds.forEach { rect ->
            val left = (rect.left.toFloat() * bitmap.width / sourceScreenWidth).coerceIn(0f, bitmap.width.toFloat())
            val top = (rect.top.toFloat() * bitmap.height / sourceScreenHeight).coerceIn(0f, bitmap.height.toFloat())
            val right = (rect.right.toFloat() * bitmap.width / sourceScreenWidth).coerceIn(0f, bitmap.width.toFloat())
            val bottom = (rect.bottom.toFloat() * bitmap.height / sourceScreenHeight).coerceIn(0f, bitmap.height.toFloat())
            if (right > left && bottom > top) canvas.drawRect(left, top, right, bottom, paint)
        }
        return true
    }

    private fun stopCapture() {
        runCatching { display?.release() }; display = null
        runCatching { reader?.setOnImageAvailableListener(null, null); reader?.close() }; reader = null
        val activeProjection = projection
        projection = null
        runCatching { activeProjection?.stop() }
        runCatching { worker?.quitSafely() }; worker = null; handler = null
        latestFrame = null
        liveFrameRateGate.reset()
        isActive = false
        listeners.clear()
        runCatching { stopForeground(STOP_FOREGROUND_REMOVE) }
    }

    override fun onDestroy() { stopCapture(); super.onDestroy() }

    companion object {
        const val ACTION_STOP = "com.opensky.mobile.STOP_SCREEN"
        const val EXTRA_RESULT = "projection_result"
        const val EXTRA_DATA = "projection_data"
        const val CHANNEL = "ultron_screen_share"
        const val NOTIFICATION_ID = 7321
        const val MAX_JPEG_BYTES = 300_000
        @Volatile var latestFrame: String? = null
            private set
        @Volatile var isActive: Boolean = false
            private set
        @Volatile var lastError: String? = null
            private set
        val listeners = CopyOnWriteArraySet<(String) -> Unit>()
    }
}
