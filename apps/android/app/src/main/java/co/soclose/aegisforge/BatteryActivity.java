package co.soclose.aegisforge;

import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** The battery: how full, how hot, how worn, and which apps are never put to sleep. */
public class BatteryActivity extends BaseActivity {

    private static final long EVERY_MS = 5_000;
    private final Handler clock = new Handler(Looper.getMainLooper());
    private final Runnable tick = new Runnable() {
        @Override public void run() { show(); clock.postDelayed(this, EVERY_MS); }
    };
    private TextView level, advice;
    private LinearLayout readings, awake, curve;
    private int span, what;
    private boolean allApps;
    private volatile boolean gone;

    @Override protected int door() { return BATTERY; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        advice = new Ui(this).body("");
        startPage(R.string.cat_battery, advice);
        level = ui.strong("--", 44);
        page.addView(level, ui.lp(-1, -2, 14));
        curve = ui.card();
        page.addView(curve);
        readings = ui.card();
        page.addView(readings);
        page.addView(ui.main(getString(R.string.bat_who), v -> openSettings(Intent.ACTION_POWER_USAGE_SUMMARY)));
        side.addView(ui.section(getString(R.string.bat_awake)));
        TextView why = ui.body(getString(R.string.bat_awake_why));
        side.addView(why, ui.lp(-1, -2, 6));
        awake = ui.column();
        side.addView(awake);
    }

    @Override protected void onFrame(boolean wide, boolean panes) {
        Ui.move(curve, panes ? side : page, panes ? 0 : 1);
    }

    @Override protected void onResume() { super.onResume(); tick.run(); loadAwake(); }
    @Override protected void onPause() { clock.removeCallbacks(tick); super.onPause(); }
    @Override protected void onDestroy() { gone = true; super.onDestroy(); }

    private void show() {
        BatteryInfo b = BatteryReader.read(this);
        level.setText(Words.pct(b.pct));
        List<History.Row> past = History.record(this, DeviceStats.read(this), b);
        advice.setText(Words.advice(this, b));      // after the history: it knows if the level rises
        int ma = b.currentMa();
        currentLeft = b.charging && (currentLeft || (ma < 0 && ma != Integer.MIN_VALUE));
        if (past.size() != drawn) { drawn = past.size(); curve(past); }
        readings.removeAllViews();
        String state = getString(b.losing() ? R.string.bat_losing : b.charging ? R.string.bat_charging : b.plugged ? R.string.bat_plugged : R.string.bat_on);
        add(R.string.bat_state, state);
        if (b.showsFullIn(currentLeft)) add(R.string.bat_full_in, duration(b.msToFull));
        add(R.string.bat_temp, b.hasTemp() ? String.format(Locale.getDefault(), "%.1f °C", b.tempTenths / 10f) : "--");
        add(R.string.bat_current, ma == Integer.MIN_VALUE ? "--" : (ma > 0 ? "+" : "") + ma + " mA");
        add(R.string.bat_health, health(b.health));
        int full = b.fullMah();
        add(R.string.bat_capacity, full < 0 ? "--" : getString(R.string.bat_about_mah, full));
        if (b.cycles > 0) add(R.string.bat_cycles, String.valueOf(b.cycles));
    }

    private int drawn = -1;
    /** A current was seen leaving the battery since it was plugged in: kept, so the line does not blink. */
    private boolean currentLeft;

    private void curve(List<History.Row> past) {
        curve.removeAllViews();
        long now = System.currentTimeMillis(), from = now - (span == 0 ? 24L : 168L) * 3600_000L;
        List<double[]> pts = History.series(past, what == 0 ? History.What.LEVEL : History.What.TEMP, from);
        // a young history fills the width instead of hiding in a corner; one hour at least
        if (!pts.isEmpty()) from = Math.max(from, Math.min((long) pts.get(0)[0], now - 3600_000L));
        ChartView c = new ChartView(this, false, what == 0 ? R.color.series_1 : R.color.series_2);
        c.set(pts, from, now,
                what == 0 ? 0 : 20, what == 0 ? 100 : 45, what == 0 ? "%" : " °C", what, getString(R.string.chart_empty));
        curve.addView(ui.choices(new int[]{R.string.ch_level, R.string.bat_temp}, what, i -> { what = i; curve(past); }));
        curve.addView(c, ui.lp(-1, -2, 14));
        curve.addView(ui.choices(new int[]{R.string.ch_day, R.string.ch_week}, span, i -> { span = i; curve(past); }), ui.lp(-1, -2, 12));
    }

    private void add(int name, String value) { readings.addView(ui.reading(getString(name), value)); }

    private String health(int h) {
        switch (h) {
            case BatteryInfo.GOOD: return getString(R.string.bh_good);
            case BatteryInfo.OVERHEAT: return getString(R.string.bh_hot);
            case BatteryInfo.COLD: return getString(R.string.bh_cold);
            case BatteryInfo.DEAD: case BatteryInfo.FAILURE: case BatteryInfo.OVER_VOLTAGE: return getString(R.string.bh_bad);
            default: return "--";
        }
    }

    static String duration(long ms) {
        long min = Math.max(1, ms / 60_000);
        return min < 60 ? min + " min" : (min / 60) + " h " + String.format(Locale.US, "%02d", min % 60);
    }

    private void loadAwake() {
        new Thread(() -> {
            PackageManager pm = getPackageManager();
            PowerManager power = (PowerManager) getSystemService(POWER_SERVICE);
            List<String[]> found = new ArrayList<>();
            for (ApplicationInfo ai : pm.getInstalledApplications(0)) {
                if ((ai.flags & ApplicationInfo.FLAG_SYSTEM) != 0) continue;    // Android's own need it
                if (power != null && power.isIgnoringBatteryOptimizations(ai.packageName))
                    found.add(new String[]{String.valueOf(pm.getApplicationLabel(ai)), ai.packageName});
            }
            Collections.sort(found, (x, y) -> x[0].compareToIgnoreCase(y[0]));
            runOnUiThread(() -> { if (!gone) showAwake(found); });
        }, "aegis-awake").start();
    }

    private void showAwake(List<String[]> apps) {
        awake.removeAllViews();
        if (apps.isEmpty()) {
            awake.addView(ui.body(getString(R.string.bat_awake_none)), ui.lp(-1, -2, 10));
            return;
        }
        int n = allApps ? apps.size() : Math.min(4, apps.size());
        for (String[] a : apps.subList(0, n)) {
            awake.addView(ui.link(R.drawable.nav_apps, a[0], null, v -> startActivity(
                    new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + a[1])))));
        }
        if (n < apps.size()) awake.addView(ui.plain(getString(R.string.see_more, apps.size() - n),
                v -> { allApps = true; showAwake(apps); }));
    }
}
