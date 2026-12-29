package co.soclose.aegisforge;

import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import co.soclose.aegisforge.clean.Cleaner;
import co.soclose.aegisforge.clean.JunkScanner;
import co.soclose.aegisforge.clean.ScanResult;
import co.soclose.aegisforge.clean.Shredder;

/**
 * The cleaner funnel, CCleaner-style: Analyze -> categorized junk -> Clean. All
 * on-device, honest (it reports only what it actually freed), and guarded (it
 * scans shared storage only, never another app's sandbox). Also wipes free space.
 * Framework-only: a background thread scans/cleans, the UI thread renders.
 */
public class CleanerActivity extends BaseActivity {

    private LinearLayout permBox, scanBox, results, wipe;
    private Button btnAnalyze, btnClean, btnWipe;
    private TextView progress, total;

    private final List<CheckBox> boxes = new ArrayList<>();
    private final List<ScanResult.Bucket> buckets = new ArrayList<>();
    private volatile boolean cancelled = false;
    private volatile boolean busy = false;
    private boolean looked;

    @Override protected int door() { return CLEAN; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        startPage(R.string.cleaner_title, new Ui(this).body(getString(R.string.cleaner_tag)));
        permBox = ui.column();
        TextView why = ui.body(getString(R.string.perm_needed));
        permBox.addView(why, ui.lp(-1, -2, 16));
        permBox.addView(ui.main(getString(R.string.perm_grant), v -> requestAccess()));
        page.addView(permBox);

        scanBox = ui.column();
        btnAnalyze = ui.plain(getString(R.string.btn_analyze), v -> analyze());
        progress = ui.body("");
        progress.setMaxLines(1);
        progress.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        progress.setVisibility(View.GONE);
        total = ui.strong("", 18);
        total.setVisibility(View.GONE);
        results = ui.card();
        results.setVisibility(View.GONE);
        btnClean = ui.main(getString(R.string.btn_clean), v -> confirmClean());
        btnClean.setVisibility(View.GONE);
        scanBox.addView(btnAnalyze);
        scanBox.addView(progress, ui.lp(-1, -2, 12));
        scanBox.addView(total, ui.lp(-1, -2, 16));
        scanBox.addView(results);
        scanBox.addView(btnClean);
        wipe = ui.column();
        wipe.addView(ui.section(getString(R.string.btn_wipe)));
        wipe.addView(ui.body(getString(R.string.wipe_note)), ui.lp(-1, -2, 6));
        btnWipe = ui.plain(getString(R.string.wipe_start), v -> confirmWipe());
        wipe.addView(btnWipe);
        side.addView(wipe);
        page.addView(scanBox);
    }

    @Override protected boolean hasSide() { return hasStorageAccess(); }

    /** Unfolded: what to do on the left, what was found on the right. */
    @Override protected void onFrame(boolean wide, boolean panes) {
        if (panes) Ui.move(results, side, 0);
        else Ui.move(results, scanBox, scanBox.indexOfChild(total) + 1);
    }

    @Override
    protected void onResume() {
        super.onResume();
        gate();
        if (hasStorageAccess() && !looked) { looked = true; analyze(); }
    }

    @Override
    protected void onDestroy() {
        cancelled = true;
        super.onDestroy();
    }

    private void gate() {
        boolean ok = hasStorageAccess();
        permBox.setVisibility(ok ? View.GONE : View.VISIBLE);
        scanBox.setVisibility(ok ? View.VISIBLE : View.GONE);
        wipe.setVisibility(ok ? View.VISIBLE : View.GONE);
        if (ok != panes()) frame();
    }

    private void requestAccess() {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Intent i = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            } else {
                requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE}, 1);
            }
        } catch (Exception e) {
            startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
        }
    }

    @Override
    public void onRequestPermissionsResult(int rc, String[] perms, int[] grants) {
        super.onRequestPermissionsResult(rc, perms, grants);
        gate();
    }

    // ---- scan ----

    private void analyze() {
        if (busy) return;
        busy = true; cancelled = false;
        results.removeAllViews();
        results.setVisibility(View.GONE);
        boxes.clear(); buckets.clear();
        total.setVisibility(View.GONE);
        btnClean.setVisibility(View.GONE);
        progress.setVisibility(View.VISIBLE);
        progress.setText(getString(R.string.scanning));
        btnAnalyze.setEnabled(false);

        final File root = Environment.getExternalStorageDirectory();
        new Thread(() -> {
            final long[] last = {0};
            ScanResult res = JunkScanner.scan(root, new JunkScanner.Progress() {
                public void onDir(String name) {
                    long now = System.currentTimeMillis();
                    if (now - last[0] > 120) {
                        last[0] = now;
                        runOnUiThread(() -> progress.setText(getString(R.string.scanning) + " " + name));
                    }
                }
                public boolean cancelled() { return cancelled; }
            });
            runOnUiThread(() -> { if (!cancelled) showResult(res); });
        }, "aegis-scan").start();
    }

    private void showResult(ScanResult res) {
        busy = false;
        btnAnalyze.setEnabled(true);
        progress.setVisibility(View.GONE);
        results.removeAllViews();
        boxes.clear(); buckets.clear();

        List<ScanResult.Bucket> found = res.nonEmptyBuckets();
        if (found.isEmpty()) {
            total.setVisibility(View.VISIBLE);
            total.setText(getString(R.string.nothing_found));
            btnClean.setVisibility(View.GONE);
            return;
        }
        for (ScanResult.Bucket b : found) {
            CheckBox cb = new CheckBox(this);
            cb.setChecked(b.category.safe());
            cb.setText(getString(R.string.junk_line, getString(b.category.label), b.count()));
            cb.setTextSize(15);
            cb.setMinHeight(ui.dp(48));
            cb.setButtonTintList(getColorStateList(R.color.text));
            cb.setTextColor(getColor(R.color.text));
            LinearLayout files = ui.column();
            files.setVisibility(View.GONE);
            LinearLayout see = ui.row();
            see.setMinimumHeight(ui.dp(48));
            see.setPadding(ui.dp(8), 0, 0, 0);
            see.addView(ui.body(Health.humanBytes(b.bytes)));
            android.widget.ImageView arrow = ui.icon(R.drawable.ic_chevron, R.color.text_2, 18);
            arrow.setRotation(90);
            see.addView(arrow);
            see.setContentDescription(getString(R.string.see_files, getString(b.category.label)));
            see.setOnClickListener(v -> {
                boolean open = files.getVisibility() == View.GONE;
                if (open && files.getChildCount() == 0) preview(files, b.paths);
                files.setVisibility(open ? View.VISIBLE : View.GONE);
                arrow.setRotation(open ? 270 : 90);
            });
            results.addView(ui.line(cb, see));
            results.addView(files);
            boxes.add(cb);
            buckets.add(b);
        }
        total.setVisibility(View.VISIBLE);
        results.setVisibility(View.VISIBLE);
        total.setText(getString(R.string.junk_total, Health.humanBytes(res.totalBytes())));
        btnClean.setVisibility(View.VISIBLE);
    }

    /** The biggest files of a kind, with a picture when there is one. */
    private void preview(LinearLayout into, List<String> paths) {
        List<String> big = new ArrayList<>(paths);
        java.util.Map<String, Long> size = new java.util.HashMap<>();
        for (String p : big) size.put(p, new File(p).length());
        big.sort((x, y) -> Long.compare(size.get(y), size.get(x)));
        String root = Environment.getExternalStorageDirectory().getAbsolutePath();
        int n = Math.min(6, big.size());
        for (String p : big.subList(0, n)) {
            LinearLayout r = ui.row();
            r.setPadding(0, ui.dp(4), 0, ui.dp(4));
            r.addView(ui.thumb(p, 44));
            TextView name = ui.text(p.startsWith(root + "/") ? p.substring(root.length() + 1) : p, 13, R.color.text_2);
            LinearLayout.LayoutParams rest = new LinearLayout.LayoutParams(0, -2, 1f);
            rest.setMarginStart(ui.dp(10));
            boolean dir = new File(p).isDirectory();
            r.addView(ui.line(name, dir ? null : ui.text(Health.humanBytes(size.get(p)), 13, R.color.text)), rest);
            into.addView(r);
        }
        if (n < big.size()) into.addView(ui.text(getString(R.string.and_more, big.size() - n), 13, R.color.text_2));
    }

    // ---- clean ----

    private List<String> selectedPaths() {
        List<String> paths = new ArrayList<>();
        for (int i = 0; i < boxes.size(); i++) {
            if (boxes.get(i).isChecked()) paths.addAll(buckets.get(i).paths);
        }
        return paths;
    }

    private void confirmClean() {
        final List<String> paths = selectedPaths();
        if (paths.isEmpty()) { toast(getString(R.string.nothing_selected)); return; }
        ask(new AlertDialog.Builder(this)
                .setTitle(getResources().getQuantityString(R.plurals.clean_ask, paths.size(), paths.size()))
                .setMessage(R.string.no_way_back)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.do_delete, (d, w) -> doClean(paths))
                .create());
    }

    private void doClean(List<String> paths) {
        if (busy) return;
        busy = true;
        btnClean.setEnabled(false);
        final File root = Environment.getExternalStorageDirectory();
        new Thread(() -> {
            Cleaner.Outcome o = Cleaner.deleteAll(root, paths);
            runOnUiThread(() -> {
                busy = false;
                btnClean.setEnabled(true);
                toast(getString(R.string.freed, Health.humanBytes(o.freedBytes))
                        + (o.skipped > 0 ? " " + getString(R.string.freed_skipped, o.skipped) : ""));
                analyze();  // re-scan to reflect the new state honestly
            });
        }, "aegis-clean").start();
    }

    // ---- wipe free space ----

    private void confirmWipe() {
        ask(new AlertDialog.Builder(this)
                .setTitle(R.string.btn_wipe)
                .setMessage(R.string.wipe_ask)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.wipe_start, (d, w) -> doWipe())
                .create());
    }

    private void doWipe() {
        if (busy) return;
        busy = true; cancelled = false;
        btnWipe.setEnabled(false);
        progress.setVisibility(View.VISIBLE);
        progress.setText(R.string.wiping);
        final File dir = Environment.getExternalStorageDirectory();
        new Thread(() -> {
            long written = Shredder.wipeFreeSpace(dir, 0L, new Shredder.Progress() {
                public void onBytes(long w) {
                    runOnUiThread(() -> progress.setText(getString(R.string.wiping) + " " + Health.humanBytes(w)));
                }
                public boolean cancelled() { return cancelled; }
            });
            runOnUiThread(() -> {
                busy = false;
                btnWipe.setEnabled(true);
                progress.setVisibility(View.GONE);
                toast(getString(R.string.wiped, Health.humanBytes(written)));
            });
        }, "aegis-wipe").start();
    }

    private void toast(String s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }

}
