package com.rpk.nammacapture.camera

import org.junit.Assert.*
import org.junit.Test

class StartMeterTest {
    @Test fun missingSessionExplainsTheFailureAndALaterTapCanStart() {
        val meter = StartMeter()
        val errors = mutableListOf<String>()
        assertNull(meter.begin("R01", 100, false) { errors += it })
        assertFalse(meter.active)
        assertEquals(listOf("Camera unavailable. Try again."), errors)
        val retry = meter.begin("R01", 200, true) { fail(it) }!!
        assertTrue(meter.complete(retry))
        assertFalse(meter.active)
    }

    @Test fun oldLockCallbackCannotStartOrClearTheNextTake() {
        val meter = StartMeter()
        val old = meter.begin("R01", 100, true) { fail(it) }!!
        assertNull(meter.begin("R01", 110, true) { fail(it) })
        meter.cancel()
        assertFalse(meter.complete(old))
        // Even identical parameters must not allow a stale tick or lock callback.
        val retry = meter.begin("R01", 100, true) { fail(it) }!!
        assertFalse(meter.owns(old))
        assertFalse(meter.complete(old))
        assertTrue(meter.owns(retry))
        assertTrue(meter.complete(retry))
        assertFalse(meter.complete(retry))
    }
}
