package co.soclose.aegisforge;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class BatteryInfoTest {

    private static BatteryInfo at(int pct, int temp) {
        BatteryInfo b = new BatteryInfo();
        b.pct = pct; b.tempTenths = temp; b.health = BatteryInfo.GOOD;
        return b;
    }

    @Test public void nothing_read_says_nothing_wrong_and_invents_nothing() {
        BatteryInfo b = new BatteryInfo();
        assertEquals(BatteryInfo.Advice.NONE, b.advice());
        assertEquals(BatteryInfo.UNKNOWN, b.fullMah());
        assertEquals(Integer.MIN_VALUE, b.currentMa());
    }

    @Test public void heat_comes_before_the_rest() {
        assertEquals(BatteryInfo.Advice.NONE, at(60, 312).advice());
        assertEquals(BatteryInfo.Advice.HOT, at(5, 400).advice());
        assertEquals(BatteryInfo.Advice.VERY_HOT, at(5, 450).advice());
        assertEquals(BatteryInfo.Advice.COLD, at(60, -20).advice());
        BatteryInfo b = at(60, 500);
        b.health = BatteryInfo.DEAD;
        assertEquals(BatteryInfo.Advice.WORN_OUT, b.advice());
    }

    @Test public void low_only_matters_unplugged() {
        BatteryInfo b = at(12, 300);
        assertEquals(BatteryInfo.Advice.LOW, b.advice());
        b.plugged = true;
        assertEquals(BatteryInfo.Advice.NONE, b.advice());
    }

    @Test public void slow_charge_is_noticed_but_not_near_the_end() {
        BatteryInfo b = at(59, 312);
        b.plugged = b.charging = true;
        b.currentUa = 307_763;
        assertEquals(BatteryInfo.Advice.SLOW_CHARGE, b.advice());
        assertEquals(Health.Level.OK, b.level());        // an advice, not a fault
        b.pct = 85;                                      // the last part is slow on purpose
        assertEquals(BatteryInfo.Advice.NONE, b.advice());
        b.pct = 59; b.currentUa = 2_000_000;
        assertEquals(BatteryInfo.Advice.NONE, b.advice());
    }

    @Test public void the_estimate_beats_a_jumping_current() {
        BatteryInfo b = at(60, 310);
        b.plugged = b.charging = true;
        b.msToFull = 246 * 60_000L;                      // 6 minutes per point
        for (int ua : new int[]{-243_000, 900_000}) { b.currentUa = ua; assertEquals(BatteryInfo.Advice.SLOW_CHARGE, b.advice()); }
        b.msToFull = 60 * 60_000L;
        assertEquals(BatteryInfo.Advice.NONE, b.advice());
    }

    @Test public void a_current_in_another_unit_is_not_shown() {
        BatteryInfo b = at(59, 312);
        b.currentUa = 307;
        assertEquals(Integer.MIN_VALUE, b.currentMa());
        b.currentUa = -259_536;
        assertEquals(-259, b.currentMa());
    }

    @Test public void full_capacity_needs_a_sane_reading() {
        BatteryInfo b = at(59, 312);
        b.chargeUah = 2_920_000;
        assertEquals(4949, b.fullMah());
        b.pct = 10;
        assertEquals(BatteryInfo.UNKNOWN, b.fullMah());
    }

    @Test public void durations_read_well() {
        assertEquals("5 min", BatteryActivity.duration(5 * 60_000));
        assertEquals("1 min", BatteryActivity.duration(10));
        assertEquals("4 h 05", BatteryActivity.duration(245 * 60_000));
    }
}
