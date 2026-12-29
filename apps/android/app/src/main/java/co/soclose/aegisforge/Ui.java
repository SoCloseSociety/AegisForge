package co.soclose.aegisforge;

import android.app.Activity;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

/** The few building blocks every screen uses, so they all look and read the same.
 *  Text is never below 12 sp and anything you touch is at least 44 dp tall. */
final class Ui {
    private static final int W = ViewGroup.LayoutParams.MATCH_PARENT, H = ViewGroup.LayoutParams.WRAP_CONTENT;
    private final Activity a;

    Ui(Activity a) { this.a = a; }

    int dp(float d) { return Math.round(d * a.getResources().getDisplayMetrics().density); }

    private int width;
    private boolean wide;
    private View right;

    /** The window the page is drawn in, and its right pane. */
    void window(int widthDp, boolean isWide, View rightPane) { width = widthDp; wide = isWide; right = rightPane; }

    /** How wide a button may be. On an open phone it stays in one half, 20 dp away from the fold. */
    private int most(View b) {
        if (!wide) return Integer.MAX_VALUE;
        for (android.view.ViewParent p = b.getParent(); p != null; p = p.getParent())
            if (p == right && right.getParent() instanceof android.widget.ScrollView) return dp(320);
        return dp(Math.max(200, Math.min(320, width / 2 - 20 - 148)));
    }

    /** Put a view at a place of a column, taking it from wherever it was. */
    static void move(View v, LinearLayout to, int at) {
        if (v.getParent() == to && to.indexOfChild(v) == at) return;
        if (v.getParent() != null) ((ViewGroup) v.getParent()).removeView(v);
        to.addView(v, Math.min(at, to.getChildCount()));
    }

    LinearLayout column() {
        LinearLayout l = new LinearLayout(a);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    LinearLayout row() {
        LinearLayout l = new LinearLayout(a);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    TextView text(CharSequence s, float sp, int color) {
        TextView t = new TextView(a);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(a.getColor(color));
        return t;
    }

    TextView body(CharSequence s) { return text(s, 14, R.color.text_2); }

    TextView strong(CharSequence s, float sp) {
        TextView t = text(s, sp, R.color.text);
        t.setTypeface(null, Typeface.BOLD);
        return t;
    }

    /** Title, the thin thread under it, and one line of fresh information. */
    LinearLayout header(CharSequence title, TextView line) {
        LinearLayout h = column();
        TextView t = strong(title, 26);
        t.setAccessibilityHeading(true);
        h.addView(t);
        View thread = new View(a);
        thread.setBackgroundColor(a.getColor(R.color.thread));
        h.addView(thread, lp(dp(80), dp(2), 6));
        if (line != null) h.addView(line, lp(W, H, 10));
        return h;
    }

    TextView section(CharSequence s) {
        TextView t = strong(s, 17);
        t.setAccessibilityHeading(true);
        t.setPadding(0, dp(24), 0, 0);
        return t;
    }

    LinearLayout card() {
        LinearLayout c = column();
        c.setBackgroundResource(R.drawable.card_bg);
        c.setPadding(dp(14), dp(14), dp(14), dp(14));
        c.setLayoutParams(lp(W, H, 12));
        return c;
    }

    /** A card of a list that opens on the right: the chosen one is outlined. */
    void pick(LinearLayout card, boolean on) {
        card.setBackgroundResource(on ? R.drawable.tile_on : R.drawable.tile_bg);
        card.setPadding(dp(14), dp(14), dp(14), dp(14));
        card.setSelected(on);
    }

    Button main(CharSequence s, View.OnClickListener l) {
        return button(s, R.drawable.btn_main, R.color.main_btn_ink, l);
    }

    Button plain(CharSequence s, View.OnClickListener l) {
        return button(s, R.drawable.btn_plain, R.color.text, l);
    }

    private Button button(CharSequence s, int bg, int ink, View.OnClickListener l) {
        Button b = new Button(a) {
            @Override protected void onMeasure(int w, int h) {
                int most = most(this);
                super.onMeasure(MeasureSpec.getSize(w) > most ? MeasureSpec.makeMeasureSpec(most, MeasureSpec.EXACTLY) : w, h);
            }
        };
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(15);
        b.setTypeface(null, Typeface.BOLD);
        b.setBackgroundResource(bg);
        b.setTextColor(a.getColor(ink));
        b.setStateListAnimator(null);
        b.setMinHeight(dp(48));
        b.setMinimumHeight(dp(48));
        b.setPadding(dp(14), dp(8), dp(14), dp(8));
        b.setLayoutParams(lp(W, H, 12));
        b.setOnClickListener(l);
        return b;
    }

    /** A state is always a colour AND a word. */
    TextView pill(CharSequence s, Health.Level l) {
        TextView p = text(s, 12, l == Health.Level.BAD ? R.color.alert_ink
                : l == Health.Level.WARN ? R.color.amber_ink : R.color.mint_ink);
        p.setTypeface(null, Typeface.BOLD);
        p.setBackgroundResource(l == Health.Level.BAD ? R.drawable.pill_bad
                : l == Health.Level.WARN ? R.drawable.pill_warn : R.drawable.pill_ok);
        p.setPadding(dp(10), dp(3), dp(10), dp(3));
        return p;
    }

    /** Title on the left, something short on the right; the title wraps, never the page. */
    LinearLayout line(View left, View right) {
        LinearLayout r = row();
        r.addView(left, new LinearLayout.LayoutParams(0, H, 1f));
        if (right != null) {
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(H, H);
            p.setMarginStart(dp(10));
            r.addView(right, p);
        }
        return r;
    }

    ImageView icon(int res, int color, int sizeDp) {
        ImageView i = new ImageView(a);
        i.setImageResource(res);
        i.setColorFilter(a.getColor(color));
        i.setLayoutParams(new LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp)));
        return i;
    }

    /** A small rounded preview of a file; a plain icon until, or unless, there is a picture. */
    ImageView thumb(String path, int sizeDp) {
        ImageView i = icon(R.drawable.nav_copies, R.color.text_2, sizeDp);
        i.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        i.setBackgroundResource(R.drawable.btn_plain);
        i.setClipToOutline(true);
        i.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        Thumbs.into(i, path, dp(sizeDp));
        return i;
    }

    /** Two or three short choices side by side; the chosen one is outlined. */
    LinearLayout choices(int[] names, int chosen, java.util.function.IntConsumer pick) {
        LinearLayout r = row();
        for (int n = 0; n < names.length; n++) {
            final int k = n;
            TextView t = text(a.getString(names[n]), 14, n == chosen ? R.color.text : R.color.text_2);
            if (n == chosen) t.setTypeface(null, Typeface.BOLD);
            t.setGravity(Gravity.CENTER);
            t.setMinHeight(dp(44));
            t.setPadding(dp(8), dp(4), dp(8), dp(4));
            t.setBackgroundResource(n == chosen ? R.drawable.tile_on : R.drawable.tile_bg);
            t.setSelected(n == chosen);
            t.setOnClickListener(v -> pick.accept(k));
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(H, H, 1f);  // from its own width: no word cut in two
            if (n > 0) p.setMarginStart(dp(8));
            r.addView(t, p);
        }
        return r;
    }

    /** One entry that opens another page. */
    LinearLayout link(int icon, CharSequence title, CharSequence sub, View.OnClickListener l) {
        LinearLayout c = card();
        LinearLayout r = row();
        r.addView(icon(icon, R.color.text_2, 24));
        LinearLayout words = column();
        words.addView(strong(title, 16));
        if (sub != null) words.addView(text(sub, 13, R.color.text_2));
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, H, 1f);
        p.setMargins(dp(14), 0, dp(8), 0);
        r.addView(words, p);
        r.addView(icon(R.drawable.ic_chevron, R.color.text_2, 18));
        c.addView(r);
        c.setOnClickListener(l);
        return c;
    }

    /** Name on the left, value on the right: used for readings. */
    LinearLayout reading(CharSequence name, CharSequence value) {
        TextView v = strong(value, 15);
        v.setTypeface(Typeface.MONOSPACE);
        v.setGravity(Gravity.END);
        LinearLayout r = row();
        r.addView(body(name));                 // the name keeps its width, a long value goes to the line
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, H, 1f);
        p.setMarginStart(dp(12));
        r.addView(v, p);
        r.setPadding(0, dp(7), 0, dp(7));
        return r;
    }

    LinearLayout.LayoutParams lp(int w, int h, int topDp) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h);
        p.topMargin = dp(topDp);
        return p;
    }
}
