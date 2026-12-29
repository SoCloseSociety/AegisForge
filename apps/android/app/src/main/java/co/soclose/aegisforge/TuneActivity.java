package co.soclose.aegisforge;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;

/**
 * The phone's settings: what to fix, what is a matter of taste, what is already right.
 * Nothing changes without a tap, every change is read again, and all of it can be undone.
 */
public class TuneActivity extends BaseActivity {

    private TextView line;
    private LinearLayout body;
    private TuneStore store;
    private boolean showGood;

    @Override protected int door() { return TUNE; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        store = new TuneStore(this);
        line = new Ui(this).body("");
        startPage(R.string.cat_settings, line);
        body = ui.column();
        page.addView(body);
    }

    /** Read again each time: the user may come back from Android's own settings. */
    @Override protected void onResume() { super.onResume(); show(); }

    private void show() {
        List<Tune.Step> fix = new ArrayList<>(), choice = new ArrayList<>(), good = new ArrayList<>(), unread = new ArrayList<>();
        for (Tune.Step s : store.plan()) {
            (s.state == Tune.State.FIX ? fix : s.state == Tune.State.CHOICE ? choice
                    : s.state == Tune.State.OK ? good : unread).add(s);
        }
        line.setText(fix.isEmpty() ? getString(R.string.settings_ok)
                : getResources().getQuantityString(R.plurals.settings_fix, fix.size(), fix.size()));
        body.removeAllViews();
        side.removeAllViews();
        int seen = good.size() + fix.size();
        LinearLayout over = ui.card();
        over.addView(ui.line(ui.strong(getString(R.string.tune_score, good.size(), seen), 18), null));
        GlyphView bar = new GlyphView(this, GlyphView.Kind.CHECKS);
        bar.checks(good.size(), seen);
        over.addView(bar, ui.lp(-1, -2, 10));
        body.addView(over);

        List<Tune.Step> auto = new ArrayList<>();
        for (Tune.Step s : fix) if (s.auto) auto.add(s);
        if (auto.size() > 1) body.addView(ui.main(getString(R.string.tune_fix_all, auto.size()), v -> apply(auto)));
        for (Tune.Step s : fix) body.addView(card(s, true));

        if (!choice.isEmpty()) {
            side.addView(ui.section(getString(R.string.tune_choice)));
            for (Tune.Step s : choice) side.addView(card(s, false));
        }
        if (!unread.isEmpty()) {
            side.addView(ui.section(getString(R.string.tune_unread)));
            side.addView(ui.body(getString(R.string.tune_unread_why)), ui.lp(-1, -2, 6));
            for (Tune.Step s : unread) side.addView(card(s, false));
        }
        if (!good.isEmpty()) {
            side.addView(ui.section(getString(R.string.tune_good)));
            if (showGood) {
                LinearLayout c = ui.card();
                for (Tune.Step s : good) {
                    TextView t = ui.body(title(s));
                    t.setPadding(0, ui.dp(6), 0, ui.dp(6));
                    c.addView(t);
                }
                side.addView(c);
            } else {
                side.addView(ui.plain(getString(R.string.see_list), v -> { showGood = true; show(); }));
            }
        }
        if (!store.load().isEmpty()) {
            side.addView(ui.section(getString(R.string.tune_undo_title)));
            side.addView(ui.plain(getString(R.string.tune_undo), v -> {
                int left = Tune.undo(store, store);
                toast(left == 0 ? R.string.tune_undone : R.string.tune_undo_part);
                show();
            }));
        }
        rights();
    }

    private String title(Tune.Step s) { return Words.french() ? s.item.titleFr : s.item.titleEn; }

    private LinearLayout card(Tune.Step s, boolean toFix) {
        LinearLayout c = ui.card();
        c.addView(ui.line(ui.strong(title(s), 16),
                toFix ? ui.pill(getString(R.string.st_fix), Health.Level.WARN) : null));
        TextView why = ui.body(Words.french() ? s.item.whyFr : s.item.whyEn);
        why.setPadding(0, ui.dp(6), 0, 0);
        c.addView(why);
        List<Tune.Step> one = new ArrayList<>();
        one.add(s);
        c.addView(s.auto && s.state != Tune.State.UNREAD
                ? ui.plain(getString(R.string.tune_apply), v -> apply(one))
                : ui.plain(getString(R.string.tune_open), v -> openSettings(
                        s.item.open == null ? Settings.ACTION_SETTINGS : s.item.open)));
        return c;
    }

    private void apply(List<Tune.Step> steps) {
        int ok = 0;
        for (Tune.Step s : steps) if (Tune.apply(s, store, store)) ok++;
        if (ok == steps.size()) toast(R.string.tune_done);
        else toast(R.string.tune_refused);
        show();
    }

    /** What the app is allowed to change by itself, said once, at the bottom. */
    private void rights() {
        boolean simple = store.canWrite("system"), full = store.hasFullRight();
        if (simple && full) return;
        side.addView(ui.section(getString(R.string.tune_rights)));
        if (!simple) {
            side.addView(ui.body(getString(R.string.tune_rights_simple)), ui.lp(-1, -2, 6));
            side.addView(ui.plain(getString(R.string.tune_rights_give), v -> {
                try {
                    startActivity(new Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, Uri.parse("package:" + getPackageName())));
                } catch (Exception e) { openSettings(Settings.ACTION_SETTINGS); }
            }));
        }
        if (!full) side.addView(ui.body(getString(R.string.tune_rights_full)), ui.lp(-1, -2, 12));
    }

    private void toast(int s) { Toast.makeText(this, s, Toast.LENGTH_LONG).show(); }
}
