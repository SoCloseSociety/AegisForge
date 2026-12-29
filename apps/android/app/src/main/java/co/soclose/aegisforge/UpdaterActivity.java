package co.soclose.aegisforge;

import android.os.Bundle;
import android.widget.Button;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;

/**
 * Self-update screen. Checks the published manifest over HTTPS and, if a newer
 * AegisForge build exists, downloads it, verifies its SHA-256, and hands it to
 * the system installer. This is the ONLY place the app touches the network, and
 * only when the user taps Check.
 */
public class UpdaterActivity extends BaseActivity {

    private Button check, action;
    private TextView status;
    private volatile boolean busy = false, cancelled = false;
    private Updater.Info pending;

    @Override protected int door() { return UPDATE; }
    @Override protected boolean hasSide() { return false; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        startPage(R.string.upd_title, new Ui(this).body(getString(R.string.upd_installed, Updater.versionName(this))));
        check = ui.main(getString(R.string.upd_check), v -> check());
        page.addView(check);
        status = ui.text("", 16, R.color.text);
        page.addView(status, ui.lp(-1, -2, 16));
        action = ui.main("", v -> downloadAndInstall());
        action.setVisibility(android.view.View.GONE);
        page.addView(action);
        page.addView(ui.body(getString(R.string.upd_note)), ui.lp(-1, -2, 24));
    }

    @Override protected void onDestroy() { cancelled = true; super.onDestroy(); }

    private void check() {
        if (busy) return;
        busy = true; cancelled = false;
        check.setEnabled(false);
        action.setVisibility(android.view.View.GONE);
        status.setText(getString(R.string.upd_checking));
        new Thread(() -> {
            try {
                Updater.Info info = Updater.parse(Updater.fetchManifest());
                int installed = Updater.installedVersionCode(this);
                runOnUiThread(() -> {
                    busy = false; check.setEnabled(true);
                    if (Updater.isNewer(info.versionCode, installed)) {
                        pending = info;
                        status.setText(getString(R.string.upd_available, info.versionName));
                        action.setText(getString(R.string.upd_install));
                        action.setVisibility(android.view.View.VISIBLE);
                    } else {
                        status.setText(getString(R.string.upd_uptodate));
                    }
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    busy = false; check.setEnabled(true);
                    status.setText(getString(R.string.upd_failed));
                });
            }
        }, "aegis-updcheck").start();
    }

    private void downloadAndInstall() {
        if (busy || pending == null) return;
        busy = true;
        action.setEnabled(false);
        status.setText(getString(R.string.upd_downloading));
        final Updater.Info info = pending;
        new Thread(() -> {
            File apk = new File(getCacheDir(), "aegisforge-update.apk");
            boolean ok = Updater.download(info.apkUrl, apk, new Updater.Progress() {
                long last = 0;
                public void onBytes(long got, long total) {
                    long now = System.currentTimeMillis();
                    if (now - last > 150) {
                        last = now;
                        runOnUiThread(() -> status.setText(getString(R.string.upd_downloading) + " " + Health.humanBytes(got)
                                + (total > 0 ? " / " + Health.humanBytes(total) : "")));
                    }
                }
                public boolean cancelled() { return cancelled; }
            });
            if (!ok || !Updater.sha256Matches(apk, info.sha256)) {
                runOnUiThread(() -> {
                    busy = false; action.setEnabled(true);
                    status.setText(getString(R.string.upd_verify_failed));
                });
                return;
            }
            runOnUiThread(() -> {
                busy = false; action.setEnabled(true);
                status.setText(getString(R.string.upd_installing));
                try { Updater.install(this, apk); }
                catch (Exception e) { Toast.makeText(this, R.string.upd_not_done, Toast.LENGTH_LONG).show(); }
            });
        }, "aegis-upddl").start();
    }
}
