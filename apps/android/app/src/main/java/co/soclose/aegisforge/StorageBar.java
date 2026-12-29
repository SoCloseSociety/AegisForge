package co.soclose.aegisforge;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.View;

/** The whole storage as one bar; the list below it names and measures every part. */
final class StorageBar extends View {
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float d;
    private final StorageMap m;

    StorageBar(Context c, StorageMap m) {
        super(c);
        this.m = m;
        d = c.getResources().getDisplayMetrics().density;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    @Override protected void onMeasure(int w, int h) { setMeasuredDimension(MeasureSpec.getSize(w), Math.round(22 * d)); }

    @Override protected void onDraw(Canvas c) {
        float x = 0, w = getWidth(), h = getHeight(), gap = 2 * d;
        for (int i = 0; i <= StorageMap.N; i++) {
            float part = i < StorageMap.N ? (float) ((double) m.bytes[i] / m.total) * w : w - x;
            p.setColor(getContext().getColor(i < StorageMap.N ? StorageMap.COLORS[i] : R.color.track));
            if (part > gap) c.drawRoundRect(x, 0, x + part - (i < StorageMap.N ? gap : 0), h, 3 * d, 3 * d, p);
            x += part;
        }
    }
}
