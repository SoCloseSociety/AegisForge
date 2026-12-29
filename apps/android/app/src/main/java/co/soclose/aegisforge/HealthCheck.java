package co.soclose.aegisforge;

import java.util.ArrayList;
import java.util.List;

/**
 * One check folded into five answers: space, speed, battery, settings, security.
 * Pure logic, unit-tested off-device. Only what Android really lets an app assess;
 * the words are in the screens.
 */
public final class HealthCheck {
    private HealthCheck() {}

    public enum Cat { SPACE, SPEED, BATTERY, SETTINGS, SECURITY }

    public static final class Result {
        public final Cat cat;
        public final Health.Level level;
        Result(Cat cat, Health.Level level) { this.cat = cat; this.level = level; }
    }

    /** Old files are never urgent: they are worth a word, not an alarm. */
    static final long JUNK_WARN = 100L * 1024 * 1024;

    public static Health.Level spaceLevel(long junkBytes) {
        return junkBytes >= JUNK_WARN ? Health.Level.WARN : Health.Level.OK;
    }

    /** Room left for files and room left in memory: what makes a phone slow. */
    public static Health.Level speedLevel(Snapshot s) {
        return worst(Health.memory(s), Health.storage(s));
    }

    /** junkBytes -1 = not scanned: counted neither for nor against. */
    public static List<Result> evaluate(Snapshot s, BatteryInfo b, long junkBytes, int toFix) {
        List<Result> out = new ArrayList<>();
        out.add(new Result(Cat.SPACE, spaceLevel(junkBytes)));
        out.add(new Result(Cat.SPEED, speedLevel(s)));
        out.add(new Result(Cat.BATTERY, worst(Health.battery(s), b.level())));
        out.add(new Result(Cat.SETTINGS, toFix > 0 ? Health.Level.WARN : Health.Level.OK));
        out.add(new Result(Cat.SECURITY, Health.lock(s)));
        return out;
    }

    public static int score(Snapshot s, BatteryInfo b, long junkBytes, int toFix) {
        int score = Health.score(s);
        score -= spaceLevel(junkBytes) == Health.Level.WARN ? 8 : 0;
        score -= b.level() == Health.Level.BAD ? 20 : b.level() == Health.Level.WARN ? 8 : 0;
        score -= Math.min(12, 4 * toFix);
        return Math.max(0, score);
    }

    public static Health.Level worst(List<Result> all) {
        Health.Level w = Health.Level.OK;
        for (Result r : all) w = worst(w, r.level);
        return w;
    }

    static Health.Level worst(Health.Level a, Health.Level b) {
        return a.ordinal() >= b.ordinal() ? a : b;
    }
}
