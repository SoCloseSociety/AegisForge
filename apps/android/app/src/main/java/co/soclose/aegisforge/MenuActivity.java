package co.soclose.aegisforge;

import android.app.AlertDialog;
import android.app.TimePickerDialog;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;

import java.util.Locale;

/** Every other page, and the automatic watch. */
public class MenuActivity extends BaseActivity {

    private Button daily;
    private LinearLayout links, watch;

    @Override protected int door() { return MENU; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        startPage(R.string.nav_menu, null);
        links = ui.column();
        links.addView(ui.link(R.drawable.nav_apps, getString(R.string.apps_title), getString(R.string.apps_tag),
                v -> startActivity(new Intent(this, AppsActivity.class))));
        links.addView(ui.link(R.drawable.nav_copies, getString(R.string.dupes_title), getString(R.string.dupes_tag),
                v -> startActivity(new Intent(this, DuplicatesActivity.class))));
        links.addView(ui.link(R.drawable.nav_update, getString(R.string.upd_title),
                getString(R.string.upd_installed, Updater.versionName(this)),
                v -> startActivity(new Intent(this, UpdaterActivity.class))));
        page.addView(links);

        watch = ui.column();
        page.addView(watch);
        watch.addView(ui.section(getString(R.string.watch_title)));
        LinearLayout c = ui.card();
        Switch smart = new Switch(this);
        smart.setText(R.string.smart_label);
        smart.setTextSize(16);
        smart.setTextColor(getColor(R.color.text));
        smart.setMinHeight(ui.dp(48));
        smart.setChecked(SmartClean.isEnabled(this));
        smart.setOnCheckedChangeListener((b, on) -> {
            if (on) askNotifications();
            SmartClean.setEnabled(this, on);
        });
        c.addView(smart, ui.lp(-1, -2, 0));
        c.addView(ui.body(getString(R.string.smart_note)));
        daily = ui.plain("", v -> chooseDaily());
        c.addView(daily);
        watch.addView(c);
        showDaily();

        page.addView(ui.section(getString(R.string.widgets_title)));
        TextView w = ui.body(getString(R.string.widgets_body));
        w.setLineSpacing(0, 1.2f);
        page.addView(w, ui.lp(-1, -2, 6));
        page.addView(widget(Styles.Metric.HEALTH, HealthWidget.class));
        page.addView(widget(Styles.Metric.BATTERY, MetricWidget.class));
        side.addView(ui.section(getString(R.string.privacy_title)));
        side.addView(ui.body(getString(R.string.privacy_body)), ui.lp(-1, -2, 6));
    }

    /** With the rail, every page has its own door: only the watch and the widgets stay here. */
    @Override protected void onFrame(boolean wide, boolean panes) {
        links.setVisibility(wide ? android.view.View.GONE : android.view.View.VISIBLE);
        heading.setText(wide ? R.string.nav_watch : R.string.nav_menu);
        Ui.move(watch, panes ? side : page, panes ? 0 : 1);
    }

    /** The real widget, drawn here with today's figures, and a button that places it. */
    private LinearLayout widget(Styles.Metric m, Class<?> provider) {
        LinearLayout c = ui.card();
        android.widget.FrameLayout f = new android.widget.FrameLayout(this);
        boolean health = m == Styles.Metric.HEALTH;
        android.view.View v = WidgetRender.render(this, health ? WidgetRender.Size.M : WidgetRender.Size.S,
                Styles.Style.LUNAR, m, 0, provider).apply(this, f);
        v.setOnClickListener(null);
        v.setClickable(false);
        f.addView(v, new android.widget.FrameLayout.LayoutParams(health ? -1 : ui.dp(170), ui.dp(health ? 150 : 130)));
        c.addView(f);
        android.appwidget.AppWidgetManager w = android.appwidget.AppWidgetManager.getInstance(this);
        if (w.isRequestPinAppWidgetSupported()) c.addView(ui.plain(getString(R.string.cfg_add),
                x -> w.requestPinAppWidget(new android.content.ComponentName(this, provider), null, null)));
        return c;
    }

    private void askNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS}, 2);
        }
    }

    private void showDaily() {
        int h = SmartClean.dailyHour(this);
        daily.setText(h < 0 ? getString(R.string.daily_off)
                : getString(R.string.daily_at, String.format(Locale.US, "%02d:00", h)));
    }

    private void chooseDaily() {
        ask(new AlertDialog.Builder(this).setTitle(R.string.daily_title)
                .setItems(new CharSequence[]{getString(R.string.daily_set), getString(R.string.daily_turn_off)}, (d, which) -> {
                    if (which == 1) { SmartClean.setDailyHour(this, -1); showDaily(); return; }
                    askNotifications();
                    int cur = SmartClean.dailyHour(this);
                    ask(new TimePickerDialog(this, (tp, hour, min) -> { SmartClean.setDailyHour(this, hour); showDaily(); },
                            cur < 0 ? 3 : cur, 0, true));
                }).create());
    }
}
