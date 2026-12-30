package co.soclose.aegisforge;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.res.Configuration;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * The frame around every page. Narrow window: one column, the menu at the bottom. From
 * 600 dp: the menu becomes a rail on the left, and a page that has two things to show
 * gets two panes, each scrolling alone. Folding or unfolding rebuilds the frame only:
 * the page itself, what it already read and what is ticked stay as they are.
 */
abstract class BaseActivity extends Activity {

    static final int HOME = 0, CLEAN = 1, BATTERY = 2, TUNE = 3, MENU = 4, APPS = 5, COPIES = 6, UPDATE = 7;
    private static final int WIDE_DP = 600, RAIL_DP = 120, PANE_DP = 300, READ_DP = 560;
    private static final Class<?>[] PAGES = {MainActivity.class, CleanerActivity.class,
            BatteryActivity.class, TuneActivity.class, MenuActivity.class, AppsActivity.class,
            DuplicatesActivity.class, UpdaterActivity.class};
    private static final int[] ICONS = {R.drawable.nav_home, R.drawable.nav_clean,
            R.drawable.nav_battery, R.drawable.nav_tune, R.drawable.nav_menu, R.drawable.nav_apps,
            R.drawable.nav_copies, R.drawable.nav_update};
    private static final int[] NAMES = {R.string.nav_home, R.string.nav_clean,
            R.string.nav_battery, R.string.nav_tune, R.string.nav_menu, R.string.nav_apps,
            R.string.nav_copies, R.string.nav_update};
    private static final int[] BAR = {HOME, CLEAN, BATTERY, TUNE, MENU};
    /** With room for every page, the menu page is no longer a door to others: it is the watch. */
    private static final int[] RAIL = {HOME, CLEAN, BATTERY, TUNE, APPS, COPIES, UPDATE, MENU};

    protected Ui ui;
    /** The page's own column; fill it, the frame does the rest. */
    protected LinearLayout page;
    /** What comes next on a narrow window, and stands on the right on a wide one. */
    protected LinearLayout side;
    protected TextView heading;
    private LinearLayout head;
    private View back;
    private ScrollView scroll, scroll2;
    private AlertDialog dialog;
    private boolean panes;
    private int place;      // counts the times something put the page back at its top

    /** Which door of the menu this page belongs to. */
    protected abstract int door();

    /** True for a page the bottom bar has no door for: it shows a back arrow there. */
    protected boolean subPage() { return door() > MENU; }

    /** False while there is nothing for the right pane: an empty pane is never shown. */
    protected boolean hasSide() { return true; }

    /** Called each time the frame is built, folded or unfolded. */
    protected void onFrame(boolean wide, boolean panes) { }

    /** One step back inside the page; false when there is none left. */
    protected boolean stepBack() { return false; }

    protected final boolean panes() { return panes; }

    protected void startPage(int title, TextView line) {
        ui = new Ui(this);
        page = ui.column();
        side = ui.column();
        head = ui.column();
        LinearLayout b = ui.row();
        b.addView(ui.icon(R.drawable.ic_back, R.color.text, 22));
        TextView t = ui.body(getString(R.string.back));
        t.setPadding(ui.dp(6), 0, ui.dp(12), 0);
        b.addView(t);
        b.setMinimumHeight(ui.dp(44));
        b.setOnClickListener(v -> finish());
        back = b;
        head.addView(b, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        LinearLayout h = ui.header(getString(title), line);
        heading = (TextView) h.getChildAt(0);
        head.addView(h);
    }

    @Override
    protected void onPostCreate(Bundle state) {
        super.onPostCreate(state);
        frame();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        frame();
        if (dialog != null && dialog.isShowing()) place(dialog);
    }

    @Override
    public void onBackPressed() {
        if (!panes || !stepBack()) super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (dialog != null && dialog.isShowing()) dialog.dismiss();
        super.onDestroy();
    }

    /** Show a question: in the middle of a phone, against the right edge of an open one,
     *  so that it never sits across the fold. */
    protected void ask(AlertDialog d) {
        dialog = d;
        d.show();
        place(d);
    }

    private void place(AlertDialog d) {
        Window w = d.getWindow();
        if (w == null) return;
        int wide = getResources().getConfiguration().screenWidthDp;
        boolean right = wide >= WIDE_DP;
        w.setGravity(right ? Gravity.END | Gravity.CENTER_VERTICAL : Gravity.CENTER);
        w.setLayout(right ? ui.dp(Math.max(380, Math.min(520, wide / 2))) : ui.dp(Math.min(wide - 24, 420)),
                ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private static <T extends View> T free(T v) {
        if (v.getParent() != null) ((ViewGroup) v.getParent()).removeView(v);
        return v;
    }

    private ScrollView scroller(View content, int l, int t, int r, int b) {
        ScrollView s = new ScrollView(this);
        s.setClipToPadding(false);
        // Out of touch mode Android gives the focus to the first control, and the page would open down there.
        s.setDescendantFocusability(ViewGroup.FOCUS_BEFORE_DESCENDANTS);
        s.setPadding(ui.dp(l), ui.dp(t), ui.dp(r), ui.dp(b));
        s.addView(content);
        return s;
    }

    /** Build the frame for the window as it is now; also when a pane gets or loses its content. */
    protected final void frame() {
        if (head == null) return;
        int width = getResources().getConfiguration().screenWidthDp;
        boolean wide = width >= WIDE_DP;
        panes = wide && width - RAIL_DP >= 2 * PANE_DP && hasSide();
        int y = scroll == null ? 0 : scroll.getScrollY(), y2 = scroll2 == null ? 0 : scroll2.getScrollY();
        ui.window(width, wide, side);
        back.setVisibility(subPage() && !wide ? View.VISIBLE : View.GONE);
        onFrame(wide, panes);
        free(head); free(page); free(side);

        int fill = ViewGroup.LayoutParams.MATCH_PARENT, wrap = ViewGroup.LayoutParams.WRAP_CONTENT;
        LinearLayout body = ui.column();
        scroll2 = null;
        if (panes) {
            head.setPadding(ui.dp(12), ui.dp(16), ui.dp(12), ui.dp(4));
            body.addView(head, new LinearLayout.LayoutParams(fill, wrap));
            LinearLayout both = new LinearLayout(this);
            scroll = scroller(page, 12, 0, 4, 28);
            scroll2 = scroller(side, 4, 0, 12, 28);
            both.addView(scroll, new LinearLayout.LayoutParams(0, fill, 1f));
            both.addView(scroll2, new LinearLayout.LayoutParams(0, fill, 1f));
            body.addView(both, new LinearLayout.LayoutParams(fill, 0, 1f));
        } else {
            head.setPadding(0, 0, 0, 0);
            LinearLayout all = ui.column();
            all.addView(head);
            all.addView(page);
            all.addView(side);
            int edge = wide ? 12 : 16;
            // one column of text stays short enough to read
            int spare = wide ? Math.max(0, width - RAIL_DP - 2 * edge - READ_DP) : 0;
            scroll = scroller(all, edge, 16, edge + spare, 28);
            body.addView(scroll, new LinearLayout.LayoutParams(fill, 0, 1f));
        }
        final ScrollView s1 = scroll, s2 = scroll2;
        final int before = place;
        s1.post(() -> { if (before != place) return; s1.scrollTo(0, y); if (s2 != null) s2.scrollTo(0, y2); });

        LinearLayout root = new LinearLayout(this);
        root.setBackgroundColor(getColor(R.color.ground));
        LinearLayout nav = new LinearLayout(this);
        nav.setBackgroundColor(getColor(R.color.ground_2));
        for (int i : wide ? RAIL : BAR) {
            nav.addView(door(i, wide), wide ? new LinearLayout.LayoutParams(fill, wrap)
                    : new LinearLayout.LayoutParams(0, fill, 1f));
        }
        if (wide) {
            nav.setOrientation(LinearLayout.VERTICAL);
            nav.setPadding(ui.dp(6), ui.dp(12), ui.dp(6), ui.dp(12));
            ScrollView rail = new ScrollView(this);      // a low window: the last doors stay in reach
            rail.setBackgroundColor(getColor(R.color.ground_2));
            rail.setVerticalScrollBarEnabled(false);
            rail.addView(nav);
            root.addView(rail, new LinearLayout.LayoutParams(ui.dp(RAIL_DP), fill));
            root.addView(body, new LinearLayout.LayoutParams(0, fill, 1f));
        } else {
            root.setOrientation(LinearLayout.VERTICAL);
            root.addView(body, new LinearLayout.LayoutParams(fill, 0, 1f));
            root.addView(nav, new LinearLayout.LayoutParams(fill, wrap));
        }
        setContentView(root);
    }

    private View door(int i, boolean wide) {
        boolean on = i == door() || !wide && i == MENU && subPage();
        String name = getString(wide && i == MENU ? R.string.nav_watch : NAMES[i]);
        LinearLayout d = ui.column();
        d.setGravity(Gravity.CENTER);
        d.setMinimumHeight(ui.dp(60));
        d.setPadding(0, ui.dp(wide ? 12 : 7), 0, ui.dp(wide ? 12 : 7));
        ImageView icon = ui.icon(ICONS[i], on ? R.color.text : R.color.text_2, 22);
        d.addView(icon);
        TextView t = ui.text(name, 12, on ? R.color.text : R.color.text_2);
        if (on) t.setTypeface(null, android.graphics.Typeface.BOLD);
        t.setGravity(Gravity.CENTER);
        if (wide) {
            t.setPadding(0, ui.dp(3), 0, 0);
            d.addView(t);
            if (on) d.setBackgroundResource(R.drawable.tile_on);
        } else {
            t.setMaxLines(1);
            // a big text size must not cut the word: it shrinks to fit, never below 10 sp
            t.setAutoSizeTextTypeUniformWithConfiguration(10, 16, 1, android.util.TypedValue.COMPLEX_UNIT_SP);
            t.setTextSize(12);
            d.addView(t, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ui.dp(20)));
        }
        d.setSelected(on);
        d.setContentDescription(name);
        d.setOnClickListener(v -> go(i));
        return d;
    }

    /** A page opens at its top. Home stays alive under the others: a door gives it a new intent
     *  (Back does not, so Back finds the page where it was left). */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent.getAction() == null) toTop();        // a door, not the launcher nor an update's report
    }

    private void toTop() {
        place++;
        if (scroll != null) scroll.scrollTo(0, 0);
        sideTop();
    }

    /** Something else was chosen in the list: its detail starts at the top, the list does not move. */
    protected final void sideTop() {
        if (scroll2 != null) scroll2.scrollTo(0, 0);
    }

    /** Open a door. Back always leads home first, then out. */
    protected void go(int i) {
        if (i == door()) { toTop(); return; }
        startActivity(new Intent(this, PAGES[i])
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        overridePendingTransition(0, 0);
        if (door() != HOME) finish();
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
