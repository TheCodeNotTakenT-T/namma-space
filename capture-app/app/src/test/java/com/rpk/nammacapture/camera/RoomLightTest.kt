package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.settings.Rules
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.pow

/** One exposure for the whole room, from a turn around it with auto exposure running. */
class RoomLightTest {
    private val ns = 10_000_000L

    /** A direction as auto exposure sees it: it picks [iso] and gets [luma], with highlights starting at [highlight]. */
    private fun RoomLight.look(sector: Int, luma: Double, highlight: Int, iso: Int) =
        repeat(15) { add(sector * 30f + 15f, luma, highlight, ns, iso) }

    private fun white(light: Double, highlight: Int, seenAt: Double) = highlight * (light / seenAt).pow(1 / 2.2)

    @Test
    fun anEvenRoomKeepsTheBrightExposure() {
        val room = RoomLight()
        for (k in 0 until 12) room.look(k, 90.0, 170, 1600)
        val x = room.choose(ns * 1600.0)!!
        assertEquals(0.0, x.stopsDown, 0.05)
        assertEquals(ns * 1600.0, x.light, ns * 60.0)
        assertEquals(0.0, x.stopsOver, 1e-6)
    }

    @Test
    fun aWindowOnOneSideBringsTheExposureDownButKeepsTheRoomBright() {
        // Take R09: the dark side needs ISO 3200, the window side clips there.
        val room = RoomLight()
        for (k in 0 until 8) room.look(k, 90.0, 180, 3200)
        for (k in 8 until 12) room.look(k, 100.0, 252, 2000)
        val x = room.choose(ns * 3200.0)!!
        assertTrue("stops ${x.stopsDown}", x.stopsDown in 0.6..1.1)
        assertTrue("luma ${x.expectedLuma}", x.expectedLuma >= Rules.ROOM_LUMA_MIN - 0.5)
        assertTrue(x.light < ns * 2200.0)
    }

    @Test
    fun onlyAsDarkAsTheHighlightsNeed() {
        // A lamp just over the limit: it would start at 265 of 250 at the room's exposure.
        val room = RoomLight()
        for (k in 0 until 11) room.look(k, 90.0, 180, 1600)
        room.look(11, 80.0, 232, 1200)
        val x = room.choose(ns * 1600.0)!!
        assertTrue("stops ${x.stopsDown}", x.stopsDown in 0.05..0.5)
        assertTrue(white(x.light, 232, ns * 1200.0) <= 251)
    }

    @Test
    fun theDarkestCornerIsNotSacrificed() {
        val room = RoomLight()
        for (k in 0 until 9) room.look(k, 90.0, 180, 800)
        room.look(9, 90.0, 180, 3200)                    // a corner two stops darker than the rest
        for (k in 10 until 12) room.look(k, 110.0, 255, 400)
        val x = room.choose(ns * 800.0)!!
        val corner = 90.0 * (x.light / (ns * 3200.0)).pow(1 / 2.2)
        assertTrue("corner $corner", corner >= Rules.DARKEST_LUMA_MIN - 1)
    }

    @Test
    fun withoutATurnAroundTheStartingViewIsTheBase() {
        val room = RoomLight()
        assertNull(room.choose(ns * 1600.0))
        room.look(0, 90.0, 180, 1600)
        assertEquals(ns * 1600.0, room.choose(ns * 1600.0)!!.light, ns * 60.0)
    }

    @Test
    fun startingAtTheWindowNoLongerDarkensTheRoom() {
        val room = RoomLight()
        for (k in 0 until 10) room.look(k, 90.0, 180, 1600)
        for (k in 10 until 12) room.look(k, 110.0, 240, 200)
        val x = room.choose(ns * 200.0)!!                // metered on the window alone: 3 stops too dark for the room
        assertTrue("luma ${x.expectedLuma}", x.expectedLuma >= Rules.ROOM_LUMA_MIN - 0.5)
        assertTrue(x.light > ns * 700.0)
    }

    @Test
    fun theRoomExposureReplacesTheMeteredOne() {
        val x = ExposureMath.choose(10_000_000L, 3200, 50, ExposurePlan(LightMode.NORMAL), 10_000_000L, 4_000_000L,
            125_000L, 250_000_000L, 100, 6400, light = ns * 1600.0)
        assertEquals(10_000_000.0, x.exposureNs.toDouble(), 2e4)
        assertEquals(1600, x.iso)
        assertTrue(!x.underexposed)
    }

    @Test
    fun mainsFollowsTheCountryWhenItIsKnown() {
        assertEquals(50, ExposureMath.mainsOf("in"))
        assertEquals(60, ExposureMath.mainsOf("US"))
        assertNull(ExposureMath.mainsOf(""))
        assertNull(ExposureMath.mainsOf("jp"))           // both frequencies: let the camera decide
        assertNull(ExposureMath.mainsOf(null))
    }
}
