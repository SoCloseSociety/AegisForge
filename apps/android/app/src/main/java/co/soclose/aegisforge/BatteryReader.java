package co.soclose.aegisforge;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;
import android.os.Build;

/** Reads the battery from what Android gives every app: no permission, no root. */
final class BatteryReader {
    private BatteryReader() {}

    static BatteryInfo read(Context c) {
        BatteryInfo b = new BatteryInfo();
        try {
            Intent i = c.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            if (i != null) {
                int level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 0);
                if (level >= 0 && scale > 0) b.pct = Math.round(100f * level / scale);
                b.health = i.getIntExtra(BatteryManager.EXTRA_HEALTH, BatteryInfo.UNKNOWN);
                b.tempTenths = i.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Integer.MIN_VALUE);
                b.voltageMv = i.getIntExtra(BatteryManager.EXTRA_VOLTAGE, BatteryInfo.UNKNOWN);
                b.plugged = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0;
                b.charging = i.getIntExtra(BatteryManager.EXTRA_STATUS, 0) == BatteryManager.BATTERY_STATUS_CHARGING;
                if (Build.VERSION.SDK_INT >= 34) {
                    int n = i.getIntExtra(BatteryManager.EXTRA_CYCLE_COUNT, BatteryInfo.UNKNOWN);
                    if (n > 0) b.cycles = n;      // many phones answer 0 for "I do not count"
                }
            }
        } catch (Throwable ignored) { }
        try {
            BatteryManager m = (BatteryManager) c.getSystemService(Context.BATTERY_SERVICE);
            if (m != null) {
                b.currentUa = m.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW);
                int uah = m.getIntProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER);
                if (uah > 0) b.chargeUah = uah;
                if (Build.VERSION.SDK_INT >= 28 && b.charging) {
                    long ms = m.computeChargeTimeRemaining();
                    if (ms > 0) b.msToFull = ms;
                }
            }
        } catch (Throwable ignored) { }
        return b;
    }
}
