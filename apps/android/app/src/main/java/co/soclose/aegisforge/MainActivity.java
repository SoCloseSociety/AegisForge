package co.soclose.aegisforge;

import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.text.format.DateFormat;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.util.Date;
import java.util.List;

import co.soclose.aegisforge.clean.JunkScanner;
import co.soclose.aegisforge.clean.ScanResult;

/**
 * Home: a drawing of this phone, part by part. Touch a part to see its figure, its curve
 * and the page that takes care of it. Below, only what really needs doing.
 */
public class MainActivity extends BaseActivity {

    private static final int P_BATTERY = 0, P_MEMORY = 1, P_HEALTH = 2, P_STORAGE = 3, P_SETTINGS = 4;

    /** Everything one check found. */
    private static final class Found {
        Snapshot s; BatteryInfo b; StorageMap map; List<History.Row> past; List<HealthCheck.Result> all;
        long junk; int toFix, right, seen, score; boolean files;
        Health.Level level(HealthCheck.Cat c) {
            for (HealthCheck.Result r : all) if (r.cat == c) return r.level;
            return Health.Level.OK;
        }
    }

    private TextView answer, when;
    private LinearLayout phone, inspector, todo;
    private final LinearLayout[] rows = new LinearLayout[2];
    private Button check;
    private final LinearLayout[] tiles = new LinearLayout[5];
    private final GlyphView[] glyphs = new GlyphView[5];
    private final TextView[] values = new TextView[5];
    private int chosen = -1;
    private volatile boolean busy, gone;
    private long checkedAt;
    private Found found;

    @Override protected int door() { return HOME; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        HistoryJob.arm(this);
        answer = new Ui(this).body(getString(R.string.checking));
        answer.setTextSize(16);
        startPage(R.string.home_title, answer);
        phone = ui.column();
        phone.setBackgroundResource(R.drawable.phone_bg);
        phone.setPadding(ui.dp(10), ui.dp(12), ui.dp(10), ui.dp(12));
        phone.addView(rows[0] = tiles(P_BATTERY, P_HEALTH));
        phone.addView(rows[1] = tiles(P_STORAGE, P_SETTINGS), ui.lp(-1, -2, 8));
        inspector = ui.card();
        page.addView(phone, ui.lp(-1, -2, 12));
        page.addView(inspector);
        todo = ui.column();
        page.addView(todo);
        check = ui.plain(getString(R.string.check_now), v -> check());
        page.addView(check, ui.lp(-1, -2, 20));
        when = ui.text("", 13, R.color.text_2);
        when.setGravity(android.view.Gravity.CENTER);
        page.addView(when, ui.lp(-1, -2, 8));
        inspector.setVisibility(View.INVISIBLE);
        handle(getIntent());
    }

    /** Folded: the phone, then the detail under it. Unfolded: the parts one under the other
     *  on the left, the chosen one on the right. */
    @Override protected void onFrame(boolean wide, boolean panes) {
        Ui.move(inspector, panes ? side : page, panes ? 0 : 1);
        for (LinearLayout r : rows) {
            r.setOrientation(panes ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
            for (int i = 0; i < r.getChildCount(); i++) {
                LinearLayout.LayoutParams p = panes ? ui.lp(-1, -2, i == 0 ? 0 : 8) : new LinearLayout.LayoutParams(0, -2, 1f);
                if (!panes && i > 0) p.setMarginStart(ui.dp(8));
                r.getChildAt(i).setLayoutParams(p);
                line((LinearLayout) r.getChildAt(i), panes);
            }
        }
    }

    /** A part as a line, name, drawing, figure: the five of them fit without scrolling. */
    private void line(LinearLayout tile, boolean flat) {
        tile.setMinimumHeight(ui.dp(48));
        tile.setOrientation(flat ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        tile.setGravity(flat ? android.view.Gravity.CENTER_VERTICAL : android.view.Gravity.TOP);
        float[] share = {1.1f, 1f, 1f};
        for (int i = 0; i < 3; i++) {
            LinearLayout.LayoutParams p = flat ? new LinearLayout.LayoutParams(0, -2, share[i]) : ui.lp(-1, -2, i == 0 ? 0 : 8);
            if (flat && i > 0) p.setMarginStart(ui.dp(10));
            tile.getChildAt(i).setLayoutParams(p);
        }
        ((TextView) tile.getChildAt(2)).setGravity(flat ? android.view.Gravity.END : android.view.Gravity.START);
    }

    @Override protected boolean stepBack() {
        if (chosen <= P_BATTERY) return false;
        choose(P_BATTERY);
        sideTop();
        return true;
    }

    private LinearLayout tiles(int first, int last) {
        int[] names = {R.string.cat_battery, R.string.cfg_memory, R.string.part_health, R.string.cfg_storage, R.string.cat_settings};
        GlyphView.Kind[] kinds = {GlyphView.Kind.BATTERY, GlyphView.Kind.MEMORY, GlyphView.Kind.SHIELD, GlyphView.Kind.BAR, GlyphView.Kind.CHECKS};
        LinearLayout r = ui.row();
        for (int i = first; i <= last; i++) {
            final int k = i;
            LinearLayout t = ui.column();
            t.setPadding(ui.dp(9), ui.dp(9), ui.dp(9), ui.dp(9));
            t.setBackgroundResource(R.drawable.tile_bg);
            t.addView(one(ui.text(getString(names[i]), 12, R.color.text_2), 10, 13));
            glyphs[i] = new GlyphView(this, kinds[i]);
            t.addView(glyphs[i], ui.lp(-1, -2, 8));
            values[i] = one(ui.strong("--", 17), 12, 18);
            t.addView(values[i], ui.lp(-1, -2, 8));
            t.setOnClickListener(v -> { choose(k); sideTop(); });
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, -2, 1f);
            if (i > first) p.setMarginStart(ui.dp(8));
            r.addView(t, p);
            tiles[i] = t;
        }
        return r;
    }

    /** One line that shrinks rather than being cut. */
    private TextView one(TextView t, int min, int max) {
        t.setMaxLines(1);
        t.setHeight(Math.round((max + 6) * getResources().getDisplayMetrics().scaledDensity));
        t.setAutoSizeTextTypeUniformWithConfiguration(min, max, 1, android.util.TypedValue.COMPLEX_UNIT_SP);
        return t;
    }

    @Override
    protected void onResume() {
        super.onResume();
        // back from a page that fixed something, or the file access was just given
        if (found == null || System.currentTimeMillis() - checkedAt > 5_000 || found.files != hasStorageAccess()) check();
    }

    @Override protected void onDestroy() { gone = true; super.onDestroy(); }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handle(intent);
    }

    private void check() {
        if (busy) return;
        busy = true;
        check.setEnabled(false);
        when.setText(R.string.checking);
        final Found f = new Found();
        f.files = hasStorageAccess();
        new Thread(() -> {
            f.s = DeviceStats.read(this);
            f.b = BatteryReader.read(this);
            f.past = History.record(this, f.s, f.b);
            for (Tune.Step t : new TuneStore(this).plan()) {
                if (t.state == Tune.State.OK) f.right++;
                if (t.state == Tune.State.FIX) f.toFix++;
            }
            f.seen = f.right + f.toFix;
            f.junk = -1;
            if (f.files) {
                f.map = StorageMap.read(this, f.s);
                ScanResult r = JunkScanner.scan(Environment.getExternalStorageDirectory(), new JunkScanner.Progress() {
                    public void onDir(String name) { }
                    public boolean cancelled() { return gone; }
                });
                f.junk = r.totalBytes();
                if (!gone) Styles.junk(this, f.junk);
            }
            f.all = HealthCheck.evaluate(f.s, f.b, f.junk, f.toFix);
            f.score = HealthCheck.score(f.s, f.b, f.junk, f.toFix);
            runOnUiThread(() -> { if (!gone) show(f); });
        }, "aegis-check").start();
    }

    private void show(Found f) {
        busy = false;
        found = f;
        checkedAt = System.currentTimeMillis();
        check.setEnabled(true);
        when.setText(getString(R.string.checked_at, DateFormat.getTimeFormat(this).format(new Date(checkedAt))));
        Health.Level worst = HealthCheck.worst(f.all);
        answer.setText(worst == Health.Level.OK ? R.string.answer_ok : worst == Health.Level.WARN ? R.string.answer_watch : R.string.answer_bad);
        answer.setTextColor(getColor(worst == Health.Level.OK ? R.color.mint : worst == Health.Level.WARN ? R.color.amber : R.color.alert));

        double mem = f.s.memAvailRatio(), disk = f.s.storageFreeRatio();
        glyphs[P_BATTERY].set(Math.max(0, f.b.pct) / 100f, f.level(HealthCheck.Cat.BATTERY), f.b.charging);
        glyphs[P_MEMORY].set(mem < 0 ? 0 : (float) (1 - mem), Health.memory(f.s), false);
        glyphs[P_HEALTH].set(f.score / 100f, worst, false);
        glyphs[P_STORAGE].set(disk < 0 ? 0 : (float) (1 - disk), Health.storage(f.s), false);
        glyphs[P_SETTINGS].checks(f.right, f.seen);
        String[] v = {Words.pct(f.b.pct), Words.pct(mem < 0 ? -1 : (int) Math.round(100 * (1 - mem))), f.score + "/100",
                Words.pct(disk < 0 ? -1 : (int) Math.round(100 * (1 - disk))), f.right + "/" + f.seen};
        for (int i = 0; i < 5; i++) {
            values[i].setText(v[i]);
            tiles[i].setContentDescription(((TextView) tiles[i].getChildAt(0)).getText() + ", " + v[i]);
        }
        choose(chosen >= 0 ? chosen : P_BATTERY);
        todo(f);
        sendBroadcast(new Intent(this, HealthWidget.class).setAction(WidgetRender.ACTION_REFRESH));
        sendBroadcast(new Intent(this, MetricWidget.class).setAction(WidgetRender.ACTION_REFRESH));
    }

    private void choose(int k) {
        if (found == null) return;
        chosen = k;
        for (int i = 0; i < 5; i++) {
            tiles[i].setBackgroundResource(i == k ? R.drawable.tile_on : R.drawable.tile_bg);
            tiles[i].setSelected(i == k);
            tiles[i].setPadding(ui.dp(9), ui.dp(9), ui.dp(9), ui.dp(9));
        }
        Found f = found;
        inspector.removeAllViews();
        inspector.setVisibility(View.VISIBLE);
        inspector.addView(ui.strong(((TextView) tiles[k].getChildAt(0)).getText(), 16));
        inspector.addView(ui.strong(values[k].getText(), 38), ui.lp(-1, -2, 2));
        switch (k) {
            case P_BATTERY:
                inspector.addView(ui.body(Words.advice(this, f.b)));
                curve(f, History.What.LEVEL, R.color.series_1);
                button(R.string.go_battery, v -> go(BATTERY));
                break;
            case P_MEMORY:
                inspector.addView(ui.body(getString(R.string.speed_line, Health.humanBytes(f.s.memAvailBytes), Health.humanBytes(f.s.memTotalBytes))));
                curve(f, History.What.MEMORY, R.color.series_5);
                button(R.string.go_apps, v -> startActivity(new Intent(this, AppsActivity.class)));
                break;
            case P_HEALTH:
                for (HealthCheck.Result r : f.all) {
                    boolean read = r.cat != HealthCheck.Cat.SPACE || f.files;
                    LinearLayout l = ui.line(ui.body(cat(r.cat)), read ? ui.pill(Words.pill(this, r.level), r.level) : ui.body("--"));
                    l.setPadding(0, ui.dp(7), 0, ui.dp(7));
                    inspector.addView(l);
                }
                break;
            case P_STORAGE:
                inspector.addView(ui.body(getString(R.string.storage_line, Health.humanBytes(f.s.storageFreeBytes), Health.humanBytes(f.s.storageTotalBytes))));
                if (f.map != null) {
                    inspector.addView(new StorageBar(this, f.map), ui.lp(-1, -2, 14));
                    for (int i = 0; i < StorageMap.N; i++) inspector.addView(legend(i, f.map.bytes[i]));
                }
                button(f.files ? R.string.go_clean : R.string.perm_grant, v -> go(CLEAN));
                break;
            default:
                inspector.addView(ui.body(f.toFix == 0 ? getString(R.string.settings_ok)
                        : getResources().getQuantityString(R.plurals.settings_fix, f.toFix, f.toFix)));
                button(R.string.go_tune, v -> go(TUNE));
        }
    }

    private LinearLayout legend(int i, long bytes) {
        LinearLayout r = ui.row();
        View dot = new View(this);
        android.graphics.drawable.GradientDrawable g = new android.graphics.drawable.GradientDrawable();
        g.setColor(getColor(StorageMap.COLORS[i]));
        g.setCornerRadius(ui.dp(3));
        dot.setBackground(g);
        r.addView(dot, new LinearLayout.LayoutParams(ui.dp(12), ui.dp(12)));
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, -2, 1f);
        p.setMarginStart(ui.dp(10));
        r.addView(ui.line(ui.body(getString(StorageMap.NAMES[i])), ui.text(Health.humanBytes(bytes), 14, R.color.text)), p);
        r.setPadding(0, ui.dp(9), 0, 0);
        return r;
    }

    private void curve(Found f, History.What w, int color) {
        long now = System.currentTimeMillis(), from = now - 24L * 3600_000L;
        List<double[]> pts = History.series(f.past, w, from);
        if (!pts.isEmpty()) from = Math.max(from, (long) pts.get(0)[0]);     // fill the width from the first reading
        ChartView c = new ChartView(this, true, color);
        c.set(pts, from, now, 0, 100, "%", 0, getString(R.string.chart_empty));
        inspector.addView(c, ui.lp(-1, -2, 12));
    }

    private void button(int text, View.OnClickListener l) { inspector.addView(ui.main(getString(text), l)); }

    private String cat(HealthCheck.Cat c) {
        return getString(c == HealthCheck.Cat.SPACE ? R.string.cat_space : c == HealthCheck.Cat.SPEED ? R.string.cat_speed
                : c == HealthCheck.Cat.BATTERY ? R.string.cat_battery : c == HealthCheck.Cat.SETTINGS ? R.string.cat_settings : R.string.cat_security);
    }

    /** Only what needs a gesture; nothing at all when everything is fine. */
    private void todo(Found f) {
        todo.removeAllViews();
        if (f.toFix > 0) todo.addView(ui.link(R.drawable.nav_tune,
                getResources().getQuantityString(R.plurals.settings_fix, f.toFix, f.toFix), null, v -> go(TUNE)));
        if (!f.files) todo.addView(ui.link(R.drawable.nav_clean, getString(R.string.space_no_access), null, v -> go(CLEAN)));
        else if (f.level(HealthCheck.Cat.SPACE) != Health.Level.OK) todo.addView(ui.link(R.drawable.nav_clean,
                getString(R.string.space_line, Health.humanBytes(f.junk)), null, v -> go(CLEAN)));
        if (f.level(HealthCheck.Cat.SECURITY) != Health.Level.OK) todo.addView(ui.link(R.drawable.nav_menu,
                getString(R.string.lock_off), null, v -> openSettings(Settings.ACTION_SECURITY_SETTINGS)));
        if (todo.getChildCount() > 0) todo.addView(ui.section(getString(R.string.todo_title)), 0);
    }

    private void handle(Intent i) {
        if (i == null) return;
        if (i.getBooleanExtra("open_cleaner", false)) {     // from the notification
            i.removeExtra("open_cleaner");
            go(CLEAN);
        }
        installResult(i);
    }

    /** The self-update session reports here: show Android's own confirmation, or the outcome. */
    private void installResult(Intent i) {
        if (!"co.soclose.aegisforge.INSTALL_RESULT".equals(i.getAction())) return;
        int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, Integer.MIN_VALUE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } else if (status == PackageInstaller.STATUS_SUCCESS) {
            Toast.makeText(this, R.string.upd_done, Toast.LENGTH_LONG).show();
        } else if (status != Integer.MIN_VALUE) {
            Toast.makeText(this, R.string.upd_not_done, Toast.LENGTH_LONG).show();
        }
    }
}
