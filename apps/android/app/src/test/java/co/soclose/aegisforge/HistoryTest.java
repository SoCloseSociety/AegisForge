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
