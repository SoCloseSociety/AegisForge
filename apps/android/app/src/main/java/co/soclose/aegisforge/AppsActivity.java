package co.soclose.aegisforge;

import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.widget.LinearLayout;

import java.io.File;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * App manager + updater. Lists the user's apps biggest-first (by APK size, which
 * needs no special permission), and for each one offers Store (opens its store
 * page, where Update appears if available) and Uninstall (the system dialog).
 * Honest about the platform: an app cannot update or remove another app silently.
 */
public class AppsActivity extends BaseActivity {

    private LinearLayout list;
    private volatile boolean gone;
    private boolean all;
    private List<Row> rows = new ArrayList<>();
    private String chosen;

    private static final class Row { android.graphics.drawable.Drawable icon; String label, pkg; long size; boolean removable; }

    @Override protected int door() { return APPS; }
    @Override protected boolean hasSide() { return !rows.isEmpty(); }
    @Override protected void onDestroy() { gone = true; super.onDestroy(); }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        startPage(R.string.apps_title, new Ui(this).body(getString(R.string.updater_note)));
        list = ui.column();
        page.addView(list);
        list.addView(ui.body(getString(R.string.loading)), ui.lp(-1, -2, 16));
    }

    /** Read again on return: an app may just have been removed. */
    @Override protected void onResume() { super.onResume(); load(); }

    private void load() {
        new Thread(() -> {
            PackageManager pm = getPackageManager();
            List<Row> rows = new ArrayList<>();
            for (ApplicationInfo ai : pm.getInstalledApplications(0)) {
                if (pm.getLaunchIntentForPackage(ai.packageName) == null) continue;  // user-facing only
                Row r = new Row();
                r.pkg = ai.packageName;
                r.label = String.valueOf(pm.getApplicationLabel(ai));
                try { r.size = new File(ai.sourceDir).length(); } catch (Exception e) { r.size = 0; }
                r.removable = (ai.flags & ApplicationInfo.FLAG_SYSTEM) == 0 && !ai.packageName.equals(getPackageName());
                r.icon = pm.getApplicationIcon(ai);
                rows.add(r);
            }
            Collections.sort(rows, (a, b) -> Long.compare(b.size, a.size));
            runOnUiThread(() -> { if (!gone) { this.rows = rows; frame(); } });
        }, "aegis-apps").start();
    }

    @Override protected void onFrame(boolean wide, boolean panes) { if (!rows.isEmpty()) render(panes); }

    @Override protected boolean stepBack() {
        if (rows.isEmpty() || chosen == null || chosen.equals(rows.get(0).pkg)) return false;
        chosen = null;
        render(true);
        sideTop();
        return true;
    }

    /** One column: a card per app with its buttons. Two panes: the list, and the chosen app. */
    private void render(boolean panes) {
        list.removeAllViews();
        side.removeAllViews();
        int n = all ? rows.size() : Math.min(20, rows.size());
        Row open = rows.get(0);
        for (Row r : rows.subList(0, n)) if (r.pkg.equals(chosen)) open = r;
        for (Row r : rows.subList(0, n)) {
            LinearLayout c = ui.card();
            c.addView(head(r, 40));
            if (!panes) c.addView(buttons(r, false), ui.lp(-1, -2, 10));
            else {
                ui.pick(c, r == open);
                c.setOnClickListener(v -> { chosen = r.pkg; render(true); sideTop(); });
            }
            list.addView(c);
        }
        if (n < rows.size()) list.addView(ui.plain(getString(R.string.see_more, rows.size() - n),
                v -> { all = true; render(panes()); }));
        if (panes) {
            LinearLayout c = ui.card();
            c.addView(head(open, 56));
            c.addView(buttons(open, true));
            side.addView(c);
        }
    }

    private LinearLayout head(Row r, int size) {
        LinearLayout head = ui.row();
        android.widget.ImageView icon = new android.widget.ImageView(this);
        // each view needs its own copy: a drawable shared by two of them keeps one size
        android.graphics.drawable.Drawable.ConstantState s = r.icon.getConstantState();
        icon.setImageDrawable(s == null ? r.icon : s.newDrawable(getResources()));
        head.addView(icon, new LinearLayout.LayoutParams(ui.dp(size), ui.dp(size)));
        LinearLayout.LayoutParams rest = new LinearLayout.LayoutParams(0, -2, 1f);
        rest.setMarginStart(ui.dp(12));
        head.addView(ui.line(ui.strong(r.label, 16), ui.body(Health.humanBytes(r.size))), rest);
        return head;
    }

    private LinearLayout buttons(Row r, boolean stacked) {
        LinearLayout b = stacked ? ui.column() : ui.row();
        b.addView(ui.plain(getString(R.string.btn_store), v -> openStore(r.pkg)),
                stacked ? ui.lp(-1, -2, 14) : new LinearLayout.LayoutParams(0, -2, 1f));
        if (r.removable) {
            LinearLayout.LayoutParams p = stacked ? ui.lp(-1, -2, 10) : new LinearLayout.LayoutParams(0, -2, 1f);
            if (!stacked) p.setMarginStart(ui.dp(10));
            b.addView(ui.plain(getString(R.string.btn_uninstall), v -> uninstall(r.pkg)), p);
        }
        return b;
    }

    private void openStore(String pkg) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=" + pkg)));
        } catch (Exception e) {
            openWeb(Uri.parse("https://play.google.com/store/apps/details?id=" + pkg));
        }
    }

    private void openWeb(Uri u) {
        try { startActivity(new Intent(Intent.ACTION_VIEW, u)); }
        catch (Exception e) { android.widget.Toast.makeText(this, R.string.no_store, android.widget.Toast.LENGTH_LONG).show(); }
    }

    private void uninstall(String pkg) {
        startActivity(new Intent(Intent.ACTION_DELETE, Uri.parse("package:" + pkg)));
    }
}
