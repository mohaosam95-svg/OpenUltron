package com.opensky.mobile

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveFrameRateGateTest {
    @Test
    fun limitsLiveFramesToTenPerSecond() {
        val gate = LiveFrameRateGate()

        assertTrue(gate.shouldPublish(1_000_000_000L))
        assertFalse(gate.shouldPublish(1_099_999_999L))
        assertTrue(gate.shouldPublish(1_100_000_000L))
        assertFalse(gate.shouldPublish(1_150_000_000L))
        assertTrue(gate.shouldPublish(1_200_000_000L))
    }

    @Test
    fun resetAllowsAnImmediateFirstFrame() {
        val gate = LiveFrameRateGate()

        assertTrue(gate.shouldPublish(1_000_000_000L))
        assertFalse(gate.shouldPublish(1_050_000_000L))

        gate.reset()

        assertTrue(gate.shouldPublish(1_050_000_000L))
    }
}
