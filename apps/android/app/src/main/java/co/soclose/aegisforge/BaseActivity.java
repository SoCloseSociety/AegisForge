package co.soclose.aegisforge;

import android.app.Activity;
import android.content.Intent;
import android.content.res.Configuration;
import android.os.Build;
import android.os.Environment;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * The frame around every page: one menu, at the bottom on a narrow window and on the
 * left from 600 dp. Folding or unfolding rebuilds the frame only: the page itself, what
 * it already read and what is ticked stay as they are.
 */
abstract class BaseActivity extends Activity {

    static final int HOME = 0, CLEAN = 1, BATTERY = 2, TUNE = 3, MENU = 4;
    private static final int WIDE_DP = 600;
    private static final Class<?>[] PAGES = {MainActivity.class, CleanerActivity.class,
            BatteryActivity.class, TuneActivity.class, MenuActivity.class};
    private static final int[] ICONS = {R.drawable.nav_home, R.drawable.nav_clean,
            R.drawable.nav_battery, R.drawable.nav_tune, R.drawable.nav_menu};
    private static final int[] NAMES = {R.string.nav_home, R.string.nav_clean,
            R.string.nav_battery, R.string.nav_tune, R.string.nav_menu};

    protected Ui ui;
    /** The page's own column; fill it, the frame does the rest. */
    protected LinearLayout page;
    private ScrollView scroll;

    /** Which door of the menu this page belongs to. */
    protected abstract int door();

    /** True for a page opened from another one: it shows a back arrow. */
    protected boolean subPage() { return false; }

    /** Called each time the frame is built, folded or unfolded. */
    protected void onWide(boolean wide) { }

    protected void startPage(int title, TextView line) {
        ui = new Ui(this);
        scroll = new ScrollView(this);
        scroll.setBackgroundColor(getColor(R.color.ground));
        page = ui.column();
        scroll.addView(page);
        if (subPage()) {
            LinearLayout back = ui.row();
            back.addView(ui.icon(R.drawable.ic_back, R.color.text, 22));
            TextView t = ui.body(getString(R.string.back));
            t.setPadding(ui.dp(6), 0, ui.dp(12), 0);
            back.addView(t);
            back.setMinimumHeight(ui.dp(44));
            back.setOnClickListener(v -> finish());
            page.addView(back, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT));
        }
        page.addView(ui.header(getString(title), line));
        frame();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        if (scroll != null) frame();
    }

    private void frame() {
        boolean wide = getResources().getConfiguration().screenWidthDp >= WIDE_DP;
        int side = ui.dp(wide ? 24 : 16);
        onWide(wide);
        page.setPadding(side, ui.dp(16), side, ui.dp(28));
        if (scroll.getParent() != null) ((ViewGroup) scroll.getParent()).removeView(scroll);

        LinearLayout root = new LinearLayout(this);
        root.setBackgroundColor(getColor(R.color.ground));
        LinearLayout nav = new LinearLayout(this);
        nav.setBackgroundColor(getColor(R.color.ground_2));
        int fill = ViewGroup.LayoutParams.MATCH_PARENT, wrap = ViewGroup.LayoutParams.WRAP_CONTENT;
        for (int i = 0; i < PAGES.length; i++) {
            nav.addView(door(i), wide ? new LinearLayout.LayoutParams(fill, wrap)
                    : new LinearLayout.LayoutParams(0, fill, 1f));
        }
        if (wide) {
            nav.setOrientation(LinearLayout.VERTICAL);
            nav.setPadding(ui.dp(6), ui.dp(12), ui.dp(6), ui.dp(12));
            root.addView(nav, new LinearLayout.LayoutParams(ui.dp(120), fill));
            root.addView(scroll, new LinearLayout.LayoutParams(0, fill, 1f));
        } else {
            root.setOrientation(LinearLayout.VERTICAL);
            root.addView(scroll, new LinearLayout.LayoutParams(fill, 0, 1f));
            root.addView(nav, new LinearLayout.LayoutParams(fill, wrap));
        }
        setContentView(root);
    }

    private View door(int i) {
        boolean on = i == door();
        LinearLayout d = ui.column();
        d.setGravity(Gravity.CENTER);
        d.setMinimumHeight(ui.dp(60));
        d.setPadding(0, ui.dp(7), 0, ui.dp(7));
        ImageView icon = ui.icon(ICONS[i], on ? R.color.text : R.color.text_2, 22);
        d.addView(icon);
        TextView t = ui.text(getString(NAMES[i]), 12, on ? R.color.text : R.color.text_2);
        if (on) t.setTypeface(null, android.graphics.Typeface.BOLD);
        t.setGravity(Gravity.CENTER);
        t.setMaxLines(1);
        // a big text size must not cut the word: it shrinks to fit, never below 10 sp
        t.setAutoSizeTextTypeUniformWithConfiguration(10, 16, 1, android.util.TypedValue.COMPLEX_UNIT_SP);
        t.setTextSize(12);
        d.addView(t, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ui.dp(20)));
        d.setSelected(on);
        d.setContentDescription(getString(NAMES[i]));
        d.setOnClickListener(v -> go(i));
        return d;
    }

    /** Open a door. Back always leads home first, then out. */
    protected void go(int i) {
        if (i == door() && !subPage()) { scroll.smoothScrollTo(0, 0); return; }
        startActivity(new Intent(this, PAGES[i])
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        overridePendingTransition(0, 0);
        if (door() != HOME || subPage()) finish();
    }

    protected boolean hasStorageAccess() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) return Environment.isExternalStorageManager();
        return checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    /** Open a system page; if this phone does not have it, the general settings. */
    protected void openSettings(String action) {
        try { startActivity(new Intent(action)); }
        catch (Exception e) { startActivity(new Intent(android.provider.Settings.ACTION_SETTINGS)); }
    }
}
