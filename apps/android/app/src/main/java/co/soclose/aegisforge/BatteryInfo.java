package co.soclose.aegisforge;

/**
 * One reading of the battery. No Android type, so the judgement is unit-tested.
 * -1 means the phone does not say it: the screen shows "--", never a made-up value.
 */
public final class BatteryInfo {
    public static final int UNKNOWN = -1;
    /** Same numbers as android.os.BatteryManager.BATTERY_HEALTH_*. */
    static final int GOOD = 2, OVERHEAT = 3, DEAD = 4, OVER_VOLTAGE = 5, FAILURE = 6, COLD = 7;

    public int pct = UNKNOWN, health = UNKNOWN, cycles = UNKNOWN, voltageMv = UNKNOWN;
    public int tempTenths = Integer.MIN_VALUE;
    public boolean charging, plugged;
    /** Average or present current in microamperes; MIN_VALUE when not read. */
    public int currentUa = Integer.MIN_VALUE;
    public long chargeUah = UNKNOWN, msToFull = UNKNOWN;
    /** What the level really did since it was plugged in; gainMs is 0 while it is too early to say. */
    public int gainPts;
    public long gainMs;

    public enum Advice { NONE, HOT, VERY_HOT, COLD, WORN_OUT, LOSING, SLOW_CHARGE, LOW }

    /** Plugged in, "charging", and the level still goes down: the phone uses more than it gets. */
    public boolean losing() { return charging && gainMs > 0 && gainPts < 0; }

    /**
     * Is Android's "full in" worth showing? It only counts on the charger, so it promises an
     * hour even while the level drops. The level decides once it has been followed long enough;
     * before that, a current seen leaving the battery is enough to keep quiet.
     */
    public boolean showsFullIn(boolean sawCurrentLeave) {
        if (!charging || msToFull <= 0) return false;
        if (gainMs <= 0) return !sawCurrentLeave;
        if (gainPts < 0) return false;
        // one more point than seen: the level is rounded, the charge may be about to gain it
        return (100L - pct) * gainMs / (gainPts + 1) <= msToFull * 3 / 2;
    }

    public boolean hasTemp() { return tempTenths != Integer.MIN_VALUE; }

    /** Current in mA, or MIN_VALUE. The documented unit is uA; a phone that answers with a
     *  tiny number uses another unit, and we would rather say nothing than be 1000x off. */
    public int currentMa() {
        if (currentUa == Integer.MIN_VALUE || Math.abs((long) currentUa) < 10_000L) return Integer.MIN_VALUE;
        return currentUa / 1000;
    }

    /** What a full charge holds today, estimated from the charge counter. Needs at least
     *  30%, below that one point of rounding weighs too much. */
    public int fullMah() {
        if (pct < 30 || chargeUah <= 0) return UNKNOWN;
        long mah = chargeUah / 10L / pct;
        return mah >= 500 && mah <= 30_000 ? (int) mah : UNKNOWN;
    }

    /** Android's own estimate first: the current jumps every second, the estimate does not.
     *  More than 4 minutes per point is a weak charger (a normal one needs 1 to 2). */
    boolean slowCharge() {
        if (!charging || pct < 0 || pct >= 80) return false;     // the last part is slow on purpose
        if (gainMs >= 30 * 60_000L && gainPts == 0) return true;  // half an hour for nothing
        if (msToFull > 0) return msToFull / (100 - pct) > 4 * 60_000L;
        int ma = currentMa();
        return ma > 0 && ma < 500;
    }

    /** The one thing worth saying, most serious first. */
    public Advice advice() {
        if (health == DEAD || health == FAILURE) return Advice.WORN_OUT;
        if (health == OVERHEAT || (hasTemp() && tempTenths >= 450)) return Advice.VERY_HOT;
        if (hasTemp() && tempTenths >= 400) return Advice.HOT;
        if (health == COLD || (hasTemp() && tempTenths <= 0)) return Advice.COLD;
        if (!plugged && pct >= 0 && pct < 20) return Advice.LOW;
        if (losing()) return Advice.LOSING;
        if (slowCharge()) return Advice.SLOW_CHARGE;
        return Advice.NONE;
    }

    /** Heat and wear only: the charge level itself is already judged by {@link Health}. */
    public Health.Level level() {
        switch (advice()) {
            case WORN_OUT: case VERY_HOT: return Health.Level.BAD;
            case HOT: case COLD: return Health.Level.WARN;
            default: return Health.Level.OK;
        }
    }
}
