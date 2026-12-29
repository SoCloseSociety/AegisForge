package co.soclose.aegisforge;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.text.format.DateFormat;
import android.view.MotionEvent;
import android.view.View;

import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** One curve over time. Put a finger on it to read any moment. Holes stay holes. */
final class ChartView extends View {
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG), wash = new Paint(Paint.ANTI_ALIAS_FLAG),
            grid = new Paint(), text = new Paint(Paint.ANTI_ALIAS_FLAG), dot = new Paint(Paint.ANTI_ALIAS_FLAG),
            box = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float d, sp;
    private final boolean small;
    private List<double[]> pts = new ArrayList<>();
    private long from, to;
    private double lo, hi;
    private String unit = "", empty = "";
    private int decimals;
    private float finger = -1;

    ChartView(Context c, boolean small, int color) {
        super(c);
        this.small = small;
        d = c.getResources().getDisplayMetrics().density;
        sp = c.getResources().getDisplayMetrics().scaledDensity;
        int ink = c.getColor(color);
        line.setColor(ink); line.setStyle(Paint.Style.STROKE); line.setStrokeWidth(2 * d);
        line.setStrokeJoin(Paint.Join.ROUND); line.setStrokeCap(Paint.Cap.ROUND);
        wash.setColor(ink); wash.setAlpha(28);
        dot.setColor(ink);
        grid.setColor(c.getColor(R.color.line)); grid.setStrokeWidth(Math.max(1, d));
        text.setColor(c.getColor(R.color.text_2)); text.setTextSize(12 * sp); text.setTypeface(Typeface.MONOSPACE);
        box.setColor(c.getColor(R.color.raised));
    }

    /** lo..hi is the axis; it widens by itself if a value falls outside. */
    void set(List<double[]> points, long from, long to, double lo, double hi, String unit, int decimals, String empty) {
        pts = points; this.from = from; this.to = Math.max(to, from + 1); this.unit = unit;
        this.decimals = decimals; this.empty = empty;
        for (double[] p : points) { lo = Math.min(lo, Math.floor(p[1] / 5) * 5); hi = Math.max(hi, Math.ceil(p[1] / 5) * 5); }
        this.lo = lo; this.hi = hi;
        if (points.size() < 2) setContentDescription(empty);
        else {
            double min = Double.MAX_VALUE, max = -Double.MAX_VALUE;
            for (double[] p : points) { min = Math.min(min, p[1]); max = Math.max(max, p[1]); }
            setContentDescription(getContext().getString(R.string.chart_said, num(min), num(max), num(points.get(points.size() - 1)[1])));
        }
        finger = -1;
        invalidate();
    }

    private String num(double v) { return String.format(Locale.getDefault(), "%." + decimals + "f", v) + unit; }
    private float left() { return small ? 0 : text.measureText(axis(hi)) + 8 * d; }
    private float right() { return getWidth() - 6 * d; }
    private float top() { return 6 * d; }
    private float bottom() { return getHeight() - (small ? 4 * d : 12 * sp + 10 * d); }
    private float x(double t) { return (float) (left() + (t - from) / (to - from) * (right() - left())); }
    private float y(double v) { return (float) (bottom() - (v - lo) / (hi - lo) * (bottom() - top())); }
    private String axis(double v) { return String.valueOf(Math.round(v)); }

    @Override protected void onMeasure(int w, int h) {
        setMeasuredDimension(MeasureSpec.getSize(w), Math.round(small ? 64 * d : 150 * d + 12 * sp));
    }

    @Override protected void onDraw(Canvas c) {
        if (!small) {
            for (int i = 0; i <= 2; i++) {
                double v = lo + (hi - lo) * i / 2;
                c.drawLine(left(), y(v), right(), y(v), grid);
                String s = axis(v);
                c.drawText(s, left() - 6 * d - text.measureText(s), y(v) + 4 * sp, text);
            }
            java.text.DateFormat f = to - from > 26 * 3600_000L
                    ? new java.text.SimpleDateFormat("EEE", Locale.getDefault()) : DateFormat.getTimeFormat(getContext());
            float last = -1;
            String now = f.format(new Date(to));
            float end = right() - text.measureText(now);       // "now" always keeps its place
            c.drawText(now, end, getHeight() - 3 * d, text);
            for (int i = 0; i < 3; i++) {
                long t = from + (to - from) * i / 3;
                String s = f.format(new Date(t));
                float w = text.measureText(s), at = Math.max(left(), x(t) - w / 2);
                if (at < last + 8 * d || at + w > end - 8 * d) continue;       // never two labels on top of each other
                c.drawText(s, at, getHeight() - 3 * d, text);
                last = at + w;
            }
        }
        if (pts.size() < 2) {
            Paint p = new Paint(text);
            p.setTypeface(null);
            float w = p.measureText(empty), room = right() - left();
            if (w > room) p.setTextSize(p.getTextSize() * room / w);
            c.drawText(empty, left() + (room - Math.min(w, room)) / 2, (top() + bottom()) / 2, p);
            return;
        }
        Path run = null;
        float startX = 0, px = 0;
        double before = 0;
        for (double[] p : pts) {
            float px2 = x(p[0]), py = y(p[1]);
            if (run != null && p[0] - before > History.HOLE_MS) { close(c, run, startX, px); run = null; }
            if (run == null) { run = new Path(); run.moveTo(px2, py); startX = px2; } else run.lineTo(px2, py);
            px = px2; before = p[0];
        }
        close(c, run, startX, px);
        double[] end = pts.get(pts.size() - 1);
        ring(c, x(end[0]), y(end[1]));
        if (finger >= 0 && !small) tip(c);
    }

    private void close(Canvas c, Path run, float x0, float x1) {
        Path under = new Path(run);
        under.lineTo(x1, bottom());
        under.lineTo(x0, bottom());
        under.close();
        c.drawPath(under, wash);
        c.drawPath(run, line);
    }

    private void ring(Canvas c, float x, float y) {
        Paint s = new Paint(Paint.ANTI_ALIAS_FLAG);
        s.setColor(getContext().getColor(R.color.surface));
        c.drawCircle(x, y, 6 * d, s);
        c.drawCircle(x, y, 4 * d, dot);
    }

    private void tip(Canvas c) {
        double[] best = pts.get(0);
        for (double[] p : pts) if (Math.abs(x(p[0]) - finger) < Math.abs(x(best[0]) - finger)) best = p;
        float x = x(best[0]);
        c.drawLine(x, top(), x, bottom(), text);
        ring(c, x, y(best[1]));
        String s = num(best[1]) + "  " + DateFormat.getTimeFormat(getContext()).format(new Date((long) best[0]));
        Paint ink = new Paint(text);
        ink.setColor(getContext().getColor(R.color.text));
        float w = ink.measureText(s) + 16 * d, at = Math.max(left(), Math.min(right() - w, x - w / 2));
        float h = 12 * sp + 14 * d, y = y(best[1]) > (top() + bottom()) / 2 ? top() : bottom() - h - 4 * d;
        c.drawRoundRect(at, y, at + w, y + h, 8 * d, 8 * d, box);
        c.drawText(s, at + 8 * d, y + h - 8 * d, ink);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (small || pts.size() < 2) return super.onTouchEvent(e);
        int a = e.getActionMasked();
        if (a == MotionEvent.ACTION_DOWN || a == MotionEvent.ACTION_MOVE) { finger = Math.max(0, e.getX()); invalidate(); return true; }
        if (a == MotionEvent.ACTION_CANCEL) { finger = -1; invalidate(); }
        if (a == MotionEvent.ACTION_UP) performClick();
        return true;
    }

    @Override public boolean performClick() { return super.performClick(); }
}
