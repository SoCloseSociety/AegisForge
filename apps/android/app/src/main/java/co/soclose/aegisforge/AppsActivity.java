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

    private static final class Row { android.graphics.drawable.Drawable icon; String label, pkg; long size; boolean removable; }

    @Override protected int door() { return MENU; }
    @Override protected boolean subPage() { return true; }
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
            runOnUiThread(() -> { if (!gone) render(rows); });
        }, "aegis-apps").start();
    }

    private void render(List<Row> rows) {
        list.removeAllViews();
        int n = all ? rows.size() : Math.min(20, rows.size());
        for (Row r : rows.subList(0, n)) {
            LinearLayout c = ui.card();
            LinearLayout head = ui.row();
            android.widget.ImageView icon = new android.widget.ImageView(this);
            icon.setImageDrawable(r.icon);
            head.addView(icon, new LinearLayout.LayoutParams(ui.dp(40), ui.dp(40)));
            LinearLayout.LayoutParams rest = new LinearLayout.LayoutParams(0, -2, 1f);
            rest.setMarginStart(ui.dp(12));
            head.addView(ui.line(ui.strong(r.label, 16), ui.body(Health.humanBytes(r.size))), rest);
            c.addView(head);
            LinearLayout b = ui.row();
            LinearLayout.LayoutParams half = new LinearLayout.LayoutParams(0, -2, 1f);
            b.addView(ui.plain(getString(R.string.btn_store), v -> openStore(r.pkg)), half);
            if (r.removable) {
                LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, -2, 1f);
                p.setMarginStart(ui.dp(10));
                b.addView(ui.plain(getString(R.string.btn_uninstall), v -> uninstall(r.pkg)), p);
            }
            c.addView(b, ui.lp(-1, -2, 10));
            list.addView(c);
        }
        if (n < rows.size()) list.addView(ui.plain(getString(R.string.see_more, rows.size() - n),
                v -> { all = true; render(rows); }));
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
