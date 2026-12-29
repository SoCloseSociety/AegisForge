package co.soclose.aegisforge;

import android.content.Context;

/** Turns the pure answers of {@link Health} into words, for the screens and the widgets. */
final class Words {
    private Words() {}

    static String say(Context c, Snapshot s) {
        switch (Health.say(s)) {
            case BATTERY_EMPTY: return c.getString(R.string.say_battery_empty, s.batteryPct);
            case STORAGE_FULL: return c.getString(R.string.say_storage_full);
            case MEMORY_BAD: return c.getString(R.string.say_memory_bad);
            case BATTERY_LOW: return c.getString(R.string.say_battery_low, s.batteryPct);
            case STORAGE_LOW: return c.getString(R.string.say_storage_low);
            case NO_LOCK: return c.getString(R.string.say_no_lock);
            case MEMORY_LOW: return c.getString(R.string.say_memory_low);
            case OFFLINE: return c.getString(R.string.net_off);
            default: return c.getString(R.string.say_clear);
        }
    }

    static String pill(Context c, Health.Level l) {
        return c.getString(l == Health.Level.OK ? R.string.st_ok
                : l == Health.Level.WARN ? R.string.st_watch : R.string.st_bad);
    }

    static String net(Context c, String type) {
        switch (type) {
            case "Cellular": return c.getString(R.string.net_mobile);
            case "Offline": return c.getString(R.string.net_off);
            case "Online": return c.getString(R.string.net_on);
            case "Unknown": return "--";
            default: return type;       // Wi-Fi, Ethernet: same word in both languages
        }
    }

    static String advice(Context c, BatteryInfo b) {
        switch (b.advice()) {
            case WORN_OUT: return c.getString(R.string.bat_worn);
            case VERY_HOT: return c.getString(R.string.bat_very_hot);
            case HOT: return c.getString(R.string.bat_hot);
            case COLD: return c.getString(R.string.bat_cold);
            case LOW: return c.getString(R.string.bat_low);
            case LOSING: return c.getString(R.string.bat_drain);
            case SLOW_CHARGE: return c.getString(R.string.bat_slow);
            default: return c.getString(R.string.bat_fine);
        }
    }

    static String pct(int n) { return n < 0 ? "--" : n + (french() ? "\u00a0%" : "%"); }

    static boolean french() { return "fr".equals(java.util.Locale.getDefault().getLanguage()); }
}
