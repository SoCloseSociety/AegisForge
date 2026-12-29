package co.soclose.aegisforge;

import android.os.Bundle;
import android.os.Environment;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import co.soclose.aegisforge.clean.Cleaner;
import co.soclose.aegisforge.clean.DuplicateFinder;

/**
 * Duplicate finder: scan shared storage for identical files and, per group, keep
 * one copy and delete the rest. Honest sizes, guarded deletes (reuses Cleaner,
 * which re-validates each path). Needs All Files Access (grant it on the Cleaner
 * screen).
 */
public class DuplicatesActivity extends BaseActivity {

    private LinearLayout list;
    private int shown = 30;
    private Button scan;
    private TextView status;
    private volatile boolean cancelled = false, busy = false;

    @Override protected int door() { return MENU; }
    @Override protected boolean subPage() { return true; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        startPage(R.string.dupes_title, new Ui(this).body(getString(R.string.dupes_tag)));
        scan = ui.main("", v -> { if (hasStorageAccess()) find(); else { go(CLEAN); } });
        page.addView(scan);
        status = ui.body("");
        status.setMaxLines(2);
        status.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        page.addView(status, ui.lp(-1, -2, 12));
        list = ui.column();
        page.addView(list);
    }

    @Override
    protected void onResume() {
        super.onResume();
        scan.setText(hasStorageAccess() ? R.string.btn_find_dupes : R.string.perm_grant);
    }

    @Override protected void onDestroy() { cancelled = true; super.onDestroy(); }

    private void find() {
        if (busy) return;
        busy = true; cancelled = false;
        list.removeAllViews();
        scan.setEnabled(false);
        status.setText(getString(R.string.scanning));
        final File root = Environment.getExternalStorageDirectory();
        new Thread(() -> {
            List<DuplicateFinder.Group> groups = DuplicateFinder.find(root, new DuplicateFinder.Progress() {
                long last = 0;
                public void onFile(String name) {
                    long now = System.currentTimeMillis();
                    if (now - last > 150) { last = now; runOnUiThread(() -> status.setText(getString(R.string.dupes_reading, name))); }
                }
                public boolean cancelled() { return cancelled; }
            });
            runOnUiThread(() -> { if (!cancelled) show(groups, root); });
        }, "aegis-dupes").start();
    }

    private void show(List<DuplicateFinder.Group> groups, File root) {
        busy = false;
        scan.setEnabled(true);
        list.removeAllViews();
        if (groups.isEmpty()) { status.setText(getString(R.string.dupes_none)); return; }
        long totalReclaim = 0;
        for (DuplicateFinder.Group g : groups) totalReclaim += g.reclaimable();
        status.setText(getString(R.string.dupes_total, Health.humanBytes(totalReclaim)));

        int n = Math.min(shown, groups.size());
        for (DuplicateFinder.Group g : groups.subList(0, n)) {
            LinearLayout box = ui.card();
            LinearLayout head = ui.row();
            head.addView(ui.thumb(g.paths.get(0), 56));
            TextView name = ui.strong(getString(R.string.dupes_group, g.paths.size(), Health.humanBytes(g.reclaimable())), 16);
            LinearLayout.LayoutParams rest = new LinearLayout.LayoutParams(0, -2, 1f);
            rest.setMarginStart(ui.dp(12));
            head.addView(name, rest);
            box.addView(head);
            for (String p : g.paths) {
                TextView path = ui.text(shorten(p, root), 13, R.color.text_2);
                path.setPadding(0, ui.dp(6), 0, 0);
                box.addView(path);
            }
            box.addView(ui.plain(getString(R.string.btn_del_extras), v -> askDelete(g, root, box)));
            list.addView(box);
        }
        if (n < groups.size()) list.addView(ui.plain(getString(R.string.see_more, groups.size() - n),
                v -> { shown += 30; show(groups, root); }));
    }

    private void askDelete(DuplicateFinder.Group g, File root, View box) {
        int n = g.paths.size() - 1;
        new android.app.AlertDialog.Builder(this)
                .setTitle(getResources().getQuantityString(R.plurals.clean_ask, n, n))
                .setMessage(getString(R.string.dupes_keep, shorten(g.paths.get(0), root)))
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.do_delete, (d, w) -> deleteExtras(g, root, box))
                .show();
    }

    private void deleteExtras(DuplicateFinder.Group g, File root, View box) {
        if (g.paths.size() < 2) return;
        List<String> extras = new ArrayList<>(g.paths.subList(1, g.paths.size()));  // keep the first
        new Thread(() -> {
            Cleaner.Outcome o = Cleaner.deleteAll(root, extras);
            runOnUiThread(() -> {
                Toast.makeText(this, getString(R.string.freed, Health.humanBytes(o.freedBytes)), Toast.LENGTH_SHORT).show();
                box.setVisibility(View.GONE);
            });
        }, "aegis-dupdel").start();
    }

    private String shorten(String abs, File root) {
        String r = root.getAbsolutePath();
        return abs.startsWith(r) ? "." + abs.substring(r.length()) : abs;
    }

}
