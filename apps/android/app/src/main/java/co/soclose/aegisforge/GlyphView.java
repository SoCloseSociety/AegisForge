package co.soclose.aegisforge;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;

/** The small drawing in each part of the phone: how full, at a glance. An unread part is
 *  drawn empty. The number is written next to it, so the drawing never speaks alone. */
final class GlyphView extends View {
    enum Kind { BATTERY, MEMORY, SHIELD, BAR, CHECKS }

    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float d;
    private final Kind kind;
    private float part;
    private int ink, total = 1, right;
    private boolean bolt;

    GlyphView(Context c, Kind k) {
        super(c);
        kind = k;
        d = c.getResources().getDisplayMetrics().density;
        ink = c.getColor(R.color.fill);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    void set(float part, Health.Level l, boolean bolt) {
        this.part = Math.max(0, Math.min(1, part));
        this.bolt = bolt;
        ink = getContext().getColor(l == Health.Level.BAD ? R.color.alert : l == Health.Level.WARN ? R.color.amber : R.color.fill);
        invalidate();
    }

    void checks(int right, int total) { this.right = right; this.total = Math.max(1, total); invalidate(); }

    @Override protected void onMeasure(int w, int h) {
        setMeasuredDimension(MeasureSpec.getSize(w), Math.round((kind == Kind.BAR || kind == Kind.CHECKS ? 14 : 76) * d));
    }

    private void box(Canvas c, float l, float t, float r, float b, float rad, int color) {
        p.setStyle(Paint.Style.FILL);
        p.setColor(color);
        c.drawRoundRect(l, t, r, b, rad, rad, p);
    }

    @Override protected void onDraw(Canvas c) {
        float w = getWidth(), h = getHeight();
        int track = getContext().getColor(R.color.track);
        switch (kind) {
            case BATTERY: {
                float bw = Math.min(w * .6f, 40 * d), l = (w - bw) / 2, t = 6 * d;
                box(c, w / 2 - 7 * d, 0, w / 2 + 7 * d, 8 * d, 2 * d, track);
                box(c, l, t, l + bw, h, 8 * d, track);
                float full = h - t - 6 * d;
                if (part > 0) box(c, l + 3 * d, h - 3 * d - full * part, l + bw - 3 * d, h - 3 * d, 5 * d, ink);
                if (bolt) {
                    Path b = new Path();
                    float x = w / 2, y = (t + h) / 2;
                    b.moveTo(x + 3 * d, y - 14 * d); b.lineTo(x - 8 * d, y + 3 * d); b.lineTo(x - d, y + 3 * d);
                    b.lineTo(x - 3 * d, y + 14 * d); b.lineTo(x + 8 * d, y - 3 * d); b.lineTo(x + d, y - 3 * d); b.close();
                    p.setColor(getContext().getColor(R.color.surface));
                    p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(4 * d); p.setStrokeJoin(Paint.Join.ROUND);
                    c.drawPath(b, p);
                    p.setStyle(Paint.Style.FILL); p.setColor(getContext().getColor(R.color.text));
                    c.drawPath(b, p);
                }
                break;
            }
            case MEMORY: {
                float all = Math.min(w, 72 * d), l = (w - all) / 2, gap = 6 * d, one = (all - 3 * gap) / 4;
                for (int i = 0; i < 4; i++) {
                    float x = l + i * (one + gap);
                    box(c, x, 0, x + one, h, 4 * d, track);
                    if (part > 0) box(c, x, h - h * part, x + one, h, 4 * d, ink);
                }
                break;
            }
            case SHIELD: {
                float s = Math.min(w, 62 * d), l = (w - s) / 2;
                Path b = shield(l + 2 * d, 2 * d, s - 4 * d, h - 4 * d);
                p.setStyle(Paint.Style.FILL); p.setColor(track);
                c.drawPath(b, p);
                c.save();
                c.clipRect(0, h * (1 - part), w, h);
                p.setColor(ink); p.setAlpha(90);
                c.drawPath(b, p);
                c.restore();
                p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(2.5f * d); p.setColor(ink);
                c.drawPath(b, p);
                break;
            }
            case BAR:
                box(c, 0, 0, w, h, 5 * d, track);
                if (part > 0) box(c, 0, 0, Math.max(6 * d, w * part), h, 5 * d, ink);
                break;
            default: {
                float gap = 2 * d, one = (w - gap * (total - 1)) / total;
                for (int i = 0; i < total; i++) {
                    float x = i * (one + gap);
                    box(c, x, 0, x + one, h, 2 * d, i < right ? getContext().getColor(R.color.fill)
                            : getContext().getColor(R.color.amber));
                }
            }
        }
    }

    private static Path shield(float l, float t, float w, float h) {
        Path b = new Path();
        b.moveTo(l + w / 2, t);
        b.lineTo(l + w, t + h * .16f);
        b.lineTo(l + w, t + h * .52f);
        b.cubicTo(l + w, t + h * .76f, l + w * .76f, t + h * .9f, l + w / 2, t + h);
        b.cubicTo(l + w * .24f, t + h * .9f, l, t + h * .76f, l, t + h * .52f);
        b.lineTo(l, t + h * .16f);
        b.close();
        return b;
    }
}
