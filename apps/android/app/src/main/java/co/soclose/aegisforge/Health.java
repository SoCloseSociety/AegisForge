package co.soclose.aegisforge;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * The scoring, the verdict and the human strings. Pure Java (no Android), the
 * mobile analog of the aegis CLI's {@code health} command: each dimension gets a
 * level, the levels fold into a 0..100 score and an overall verdict, and the
 * worst dimension names itself. An unknown dimension is skipped, never scored
 * as a failure.
 */
public final class Health {
    private Health() {}

    public enum Level { OK, WARN, BAD }
    public enum Verdict { OK, WATCH, RISK }

    // Thresholds. Battery leans on charging state; the rest on free ratios.
    static final int BATT_WARN = 30, BATT_BAD = 15;
    static final double STORE_WARN = 0.15, STORE_BAD = 0.05;
    static final double MEM_WARN = 0.15;
    static final int PENALTY_WARN = 12, PENALTY_BAD = 30;

    public static Level battery(Snapshot s) {
        if (s.batteryPct < 0) return Level.OK;            // unknown -> do not penalise
        if (s.charging) return s.batteryPct < BATT_BAD ? Level.WARN : Level.OK;
        if (s.batteryPct < BATT_BAD) return Level.BAD;
        if (s.batteryPct < BATT_WARN) return Level.WARN;
        return Level.OK;
    }

    public static Level storage(Snapshot s) {
        double r = s.storageFreeRatio();
        if (r < 0) return Level.OK;
        if (r < STORE_BAD) return Level.BAD;
        if (r < STORE_WARN) return Level.WARN;
        return Level.OK;
    }

    public static Level memory(Snapshot s) {
        if (s.lowMemory) return Level.BAD;
        double r = s.memAvailRatio();
        if (r < 0) return Level.OK;
        return r < MEM_WARN ? Level.WARN : Level.OK;
    }

    public static Level network(Snapshot s) {
        return "Offline".equals(s.netType) ? Level.WARN : Level.OK;
    }

    public static Level lock(Snapshot s) {
        if (s.deviceSecure == null) return Level.OK;      // unknown -> skip
        return s.deviceSecure ? Level.OK : Level.WARN;
    }

    /** All the dimensions that carry a level, including the screen-lock posture. */
    static List<Level> allLevels(Snapshot s) {
        List<Level> ls = new ArrayList<>();
        ls.add(battery(s)); ls.add(storage(s)); ls.add(memory(s));
        ls.add(network(s)); ls.add(lock(s));
        return ls;
    }

    public static int score(Snapshot s) {
        int score = 100;
        for (Level l : allLevels(s)) {
            if (l == Level.WARN) score -= PENALTY_WARN;
            else if (l == Level.BAD) score -= PENALTY_BAD;
        }
        return Math.max(0, Math.min(100, score));
    }

    public static Verdict verdict(Snapshot s) {
        boolean anyBad = false;
        for (Level l : allLevels(s)) if (l == Level.BAD) { anyBad = true; break; }
        int sc = score(s);
        if (anyBad || sc < 50) return sc < 50 ? Verdict.RISK : Verdict.WATCH;
        return sc < 80 ? Verdict.WATCH : Verdict.OK;
    }

    /** What to say first: the worst thing found, or that all is clear. The words
     *  themselves are resources (two languages), see {@link Words}. */
    public enum Say { BATTERY_EMPTY, STORAGE_FULL, MEMORY_BAD, BATTERY_LOW, STORAGE_LOW, NO_LOCK, MEMORY_LOW, OFFLINE, CLEAR }

    public static Say say(Snapshot s) {
        if (battery(s) == Level.BAD) return Say.BATTERY_EMPTY;
        if (storage(s) == Level.BAD) return Say.STORAGE_FULL;
        if (memory(s) == Level.BAD) return Say.MEMORY_BAD;
        if (battery(s) == Level.WARN) return Say.BATTERY_LOW;
        if (storage(s) == Level.WARN) return Say.STORAGE_LOW;
        if (lock(s) == Level.WARN) return Say.NO_LOCK;
        if (memory(s) == Level.WARN) return Say.MEMORY_LOW;
        if (network(s) == Level.WARN) return Say.OFFLINE;
        return Say.CLEAR;
    }

    // ---- formatting ----

    /** "1.5 GB", or "1,5 Go" on a phone in French. "--" when it was not read. */
    public static String humanBytes(long bytes) {
        if (bytes < 0) return "--";
        Locale l = Locale.getDefault();
        String b = "fr".equals(l.getLanguage()) ? "o" : "B";
        double kb = bytes / 1024.0, mb = kb / 1024.0, gb = mb / 1024.0;
        if (gb >= 10) return String.format(l, "%.0f G%s", gb, b);
        if (gb >= 1) return String.format(l, "%.1f G%s", gb, b);
        if (mb >= 1) return String.format(l, "%.0f M%s", mb, b);
        if (kb >= 1) return String.format(l, "%.0f K%s", kb, b);
        return bytes + " " + b;
    }

    public static String pct(double ratio) {
        return ratio < 0 ? "--" : Math.round(ratio * 100.0) + "%";
    }
}
