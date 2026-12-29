package co.soclose.aegisforge;

import android.content.Context;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/**
 * The phone's own past: one small line per reading, kept seven days, on this phone only.
 * It feeds the curves. A period without reading stays a hole; nothing is drawn across it.
 */
public final class History {
    private History() {}

    static final long KEEP_MS = 7L * 24 * 3600 * 1000;
    static final long MIN_GAP_MS = 60_000;
    /** Beyond this the line is cut. Readings come every 15 minutes, Android may delay them. */
    static final long HOLE_MS = 2L * 3600 * 1000;

    public static final class Row {
        public long t;
        /** -1 / MIN_VALUE when not read. */
        public int pct = -1, tempTenths = Integer.MIN_VALUE, memUsedPct = -1;
        public boolean charging;
    }

    public enum What { LEVEL, TEMP, MEMORY }

    static String encode(List<Row> rows) {
        StringBuilder b = new StringBuilder();
        for (Row r : rows) b.append(r.t).append(',').append(r.pct).append(',').append(r.tempTenths).append(',')
                .append(r.memUsedPct).append(',').append(r.charging ? 1 : 0).append('\n');
        return b.toString();
    }

    /** A damaged line is skipped, the rest is kept. */
    static List<Row> decode(String s) {
        List<Row> out = new ArrayList<>();
        for (String line : s.split("\n")) {
            String[] p = line.split(",");
            if (p.length != 5) continue;
            try {
                Row r = new Row();
                r.t = Long.parseLong(p[0]); r.pct = Integer.parseInt(p[1]); r.tempTenths = Integer.parseInt(p[2]);
                r.memUsedPct = Integer.parseInt(p[3]); r.charging = "1".equals(p[4]);
                out.add(r);
            } catch (NumberFormatException ignored) { }
        }
        return out;
    }

    /** Adds a reading unless one was just taken; forgets what is too old or from the future. */
    static boolean add(List<Row> rows, Row r) {
        for (int i = rows.size() - 1; i >= 0; i--) {
            long age = r.t - rows.get(i).t;
            if (age < 0 || age > KEEP_MS) rows.remove(i);
        }
        if (!rows.isEmpty() && r.t - rows.get(rows.size() - 1).t < MIN_GAP_MS) return false;
        rows.add(r);
        return true;
    }

    /** {time, value} pairs since a moment; an unread value gives no point. */
    static List<double[]> series(List<Row> rows, What w, long since) {
        List<double[]> out = new ArrayList<>();
        for (Row r : rows) {
            if (r.t < since) continue;
            if (w == What.LEVEL && r.pct >= 0) out.add(new double[]{r.t, r.pct});
            if (w == What.TEMP && r.tempTenths != Integer.MIN_VALUE) out.add(new double[]{r.t, r.tempTenths / 10.0});
            if (w == What.MEMORY && r.memUsedPct >= 0) out.add(new double[]{r.t, r.memUsedPct});
        }
        return out;
    }

    static final long TREND_MIN_MS = 20 * 60_000L, TREND_MS = 45 * 60_000L;

    /**
     * Follows the level back while the phone stayed plugged in, over about the last 45 minutes,
     * and tells the reading what it really gained or lost. Too short, a hole, or a level that
     * went down then up again: nothing is concluded.
     */
    static void follow(List<Row> rows, BatteryInfo b, long now) {
        b.gainPts = 0;
        b.gainMs = 0;
        if (!b.charging || b.pct < 0) return;
        long next = now;
        int lowest = b.pct;
        Row start = null;
        for (int i = rows.size() - 1; i >= 0; i--) {
            Row r = rows.get(i);
            if (!r.charging || r.pct < 0 || r.t > next || next - r.t > HOLE_MS) break;
            start = r;
            next = r.t;
            lowest = Math.min(lowest, r.pct);
            if (now - r.t >= TREND_MS) break;
        }
        if (start == null || now - start.t < TREND_MIN_MS) return;
        if (b.pct < start.pct && b.pct > lowest) return;
        b.gainPts = b.pct - start.pct;
        b.gainMs = now - start.t;
    }

    // -- on the phone --

    private static File file(Context c) { return new File(c.getFilesDir(), "history.csv"); }

    static synchronized List<Row> load(Context c) {
        try { return decode(new String(Files.readAllBytes(file(c).toPath()), StandardCharsets.UTF_8)); }
        catch (Exception e) { return new ArrayList<>(); }
    }

    static synchronized List<Row> record(Context c, Snapshot s, BatteryInfo b) {
        List<Row> rows = load(c);
        Row r = new Row();
        r.t = System.currentTimeMillis();
        r.pct = b.pct;
        r.tempTenths = b.tempTenths;
        r.charging = b.charging;
        double free = s.memAvailRatio();
        if (free >= 0) r.memUsedPct = (int) Math.round(100 * (1 - free));
        if (add(rows, r)) {
            File tmp = new File(c.getFilesDir(), "history.tmp");
            try (FileOutputStream o = new FileOutputStream(tmp)) {
                o.write(encode(rows).getBytes(StandardCharsets.UTF_8));
            } catch (Exception e) { follow(rows, b, r.t); return rows; }
            tmp.renameTo(file(c));
        }
        follow(rows, b, r.t);
        return rows;
    }
}
