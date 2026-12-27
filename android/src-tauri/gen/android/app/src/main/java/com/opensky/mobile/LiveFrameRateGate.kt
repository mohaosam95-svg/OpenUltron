package com.opensky.mobile

/**
 * Monotonic, bounded frame-rate gate for the live screen preview.
 *
 * The Android capture worker calls this before encoding each ImageReader frame.
 * It drops stale frames instead of queueing them, and keeps the live AI feed at
 * no more than 10 frames per second.
 */
internal class LiveFrameRateGate(
    private val intervalNanos: Long = 100_000_000L,
) {
    private var lastAcceptedNanos = Long.MIN_VALUE

    @Synchronized
    fun shouldPublish(nowNanos: Long): Boolean {
        if (
            lastAcceptedNanos != Long.MIN_VALUE &&
            nowNanos - lastAcceptedNanos < intervalNanos
        ) {
            return false
        }
        lastAcceptedNanos = nowNanos
        return true
    }

    @Synchronized
    fun reset() {
        lastAcceptedNanos = Long.MIN_VALUE
    }
}
