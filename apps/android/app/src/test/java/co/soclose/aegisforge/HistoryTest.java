package co.soclose.aegisforge;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.ArrayList;
import java.util.List;

import co.soclose.aegisforge.clean.JunkCategory;

public class HistoryTest {
    private static History.Row at(long t, int pct) {
        History.Row r = new History.Row();
        r.t = t; r.pct = pct;
        return r;
    }

    @Test public void written_and_read_back_the_same() {
        List<History.Row> l = new ArrayList<>();
        History.Row r = at(1_000_000, 59);
        r.tempTenths = 312; r.memUsedPct = 74; r.charging = true;
        l.add(r);
        History.Row b = History.decode(History.encode(l) + "broken,line\n1,2,x,4,5\n").get(0);
        assertEquals(1, History.decode(History.encode(l) + "broken,line\n").size());
        assertEquals(59, b.pct); assertEquals(312, b.tempTenths); assertEquals(74, b.memUsedPct); assertTrue(b.charging);
    }

    @Test public void one_a_minute_seven_days_and_no_future() {
        List<History.Row> l = new ArrayList<>();
        long now = 100L * 24 * 3600 * 1000;
        assertTrue(History.add(l, at(now - History.KEEP_MS - 1, 10)));
        assertTrue(History.add(l, at(now, 50)));
        assertEquals(1, l.size());                       // the old one is forgotten
        assertFalse(History.add(l, at(now + 30_000, 50)));
        assertTrue(History.add(l, at(now + 60_000, 51)));
        assertTrue(History.add(l, at(now - 60_000, 49))); // clock set back: no line going backwards
        assertEquals(1, l.size());
    }

    private static BatteryInfo plugged(int pct, int... minutesAgoThenPct) {
        List<History.Row> l = new ArrayList<>();
        long now = 1_000_000_000L;
        for (int i = 0; i < minutesAgoThenPct.length; i += 2) {
            History.Row r = at(now - minutesAgoThenPct[i] * 60_000L, Math.abs(minutesAgoThenPct[i + 1]));
            r.charging = minutesAgoThenPct[i + 1] > 0;      // a negative level: it was unplugged then
            l.add(r);
        }
        BatteryInfo b = new BatteryInfo();
        b.pct = pct; b.charging = b.plugged = true; b.msToFull = 306 * 60_000L;
        History.follow(l, b, now);
        return b;
    }

    @Test public void the_level_is_followed_since_the_plug() {
        BatteryInfo b = plugged(50, 60, 53, 45, 52, 15, 51, 0, 50);
        assertEquals(-2, b.gainPts);                     // 45 minutes are enough, the rest is older
        assertTrue(b.losing());
        assertEquals(10, plugged(60, 90, -70, 30, 50).gainPts);     // starts at the plug, not before
        assertEquals(-2, plugged(50, 100, 52).gainPts);  // Android may delay a reading
    }

    @Test public void no_conclusion_without_proof() {
        assertEquals(0, plugged(50).gainMs);
        assertEquals(0, plugged(50, 19, 52).gainMs);                // too early
        assertEquals(0, plugged(50, 121, 52).gainMs);               // a hole
        assertEquals(0, plugged(50, 40, 52, 10, -51).gainMs);       // unplugged ten minutes ago
        assertEquals(0, plugged(50, 45, 52, 15, 48).gainMs);        // went down, coming back up
        BatteryInfo b = new BatteryInfo();
        b.pct = 50;                                      // not charging: nothing to follow
        List<History.Row> l = new ArrayList<>();
        l.add(at(0, 60));
        History.follow(l, b, 30 * 60_000L);
        assertEquals(0, b.gainMs);
    }

    @Test public void full_in_is_only_said_when_the_level_agrees() {
        assertFalse(plugged(50, 45, 52).showsFullIn(false));        // the Fold on a weak USB port
        assertFalse(plugged(50, 45, 50).showsFullIn(false));
        assertFalse(plugged(51, 45, 50).showsFullIn(false));        // 1 point in 45 min is not 5 hours
        assertTrue(plugged(57, 45, 50).showsFullIn(true));          // it does rise: the current's sign lied
        assertTrue(plugged(50).showsFullIn(false));
        assertFalse(plugged(50).showsFullIn(true));                 // no history yet, current going out
    }

    @Test public void a_charge_that_gives_nothing_gets_its_advice() {
        assertEquals(BatteryInfo.Advice.LOSING, plugged(50, 45, 52).advice());
        BatteryInfo flat = plugged(50, 45, 50);
        flat.msToFull = 50 * 60_000L;                    // Android promises a fast charge
        assertEquals(BatteryInfo.Advice.SLOW_CHARGE, flat.advice());
        flat.pct = 85;                                   // many phones hold at 80 or 85 on purpose
        assertEquals(BatteryInfo.Advice.NONE, flat.advice());
        BatteryInfo hot = plugged(50, 45, 52);
        hot.tempTenths = 460;
        assertEquals(BatteryInfo.Advice.VERY_HOT, hot.advice());
    }

    @Test public void an_unread_value_gives_no_point() {
        List<History.Row> l = new ArrayList<>();
        l.add(at(1, -1)); l.add(at(2, 40)); l.add(at(3, 41));
        assertEquals(2, History.series(l, History.What.LEVEL, 0).size());
        assertEquals(1, History.series(l, History.What.LEVEL, 3).size());
        assertEquals(0, History.series(l, History.What.TEMP, 0).size());
    }

    @Test public void storage_adds_up() {
        StorageMap m = new StorageMap();
        m.bytes[StorageMap.slot(1)] = 30; m.bytes[StorageMap.slot(3)] = 20; m.bytes[StorageMap.slot(0)] = 5;
        m.finish(100, 200);
        assertEquals(45, m.bytes[StorageMap.APPS]);
        m.finish(10, 200);
        assertEquals(0, m.bytes[StorageMap.APPS]);
    }

    @Test public void only_what_android_makes_again_is_ticked() {
        assertTrue(JunkCategory.THUMBNAILS.safe());
        assertFalse(JunkCategory.TEMP_LOG.safe());       // a .bak may be someone's only copy
        assertFalse(JunkCategory.OLD_APK.safe());
    }

    @Test public void previews_know_their_files() {
        assertEquals(Thumbs.Type.PICTURE, Thumbs.type("/a/B.JPG"));
        assertEquals(Thumbs.Type.VIDEO, Thumbs.type("/a/b.mp4"));
        assertEquals(Thumbs.Type.OTHER, Thumbs.type("/a/b.pdf"));
    }
}
