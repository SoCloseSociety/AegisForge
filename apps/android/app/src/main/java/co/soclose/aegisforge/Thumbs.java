package co.soclose.aegisforge;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.ThumbnailUtils;
import android.provider.MediaStore;
import android.widget.ImageView;

import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Small previews of pictures and videos, made off the screen thread, never stored. */
final class Thumbs {
    private Thumbs() {}
    private static final ExecutorService POOL = Executors.newFixedThreadPool(2);

    enum Type { PICTURE, VIDEO, OTHER }

    static Type type(String path) {
        String p = path.toLowerCase(Locale.US);
        if (p.matches(".*\\.(jpe?g|png|webp|gif|bmp|heic|heif)")) return Type.PICTURE;
        return p.matches(".*\\.(mp4|mkv|webm|3gp|mov|avi)") ? Type.VIDEO : Type.OTHER;
    }

    /** False if this kind of file has no picture to show. */
    static boolean into(ImageView v, String path, int px) {
        Type t = type(path);
        if (t == Type.OTHER) return false;
        v.setTag(path);
        POOL.execute(() -> {
            Bitmap b = null;
            try {
                if (t == Type.VIDEO) b = ThumbnailUtils.createVideoThumbnail(path, MediaStore.Video.Thumbnails.MINI_KIND);
                else {
                    BitmapFactory.Options o = new BitmapFactory.Options();
                    o.inJustDecodeBounds = true;
                    BitmapFactory.decodeFile(path, o);
                    o.inSampleSize = Math.max(1, Integer.highestOneBit(Math.max(1, Math.min(o.outWidth, o.outHeight) / px)));
                    o.inJustDecodeBounds = false;
                    b = BitmapFactory.decodeFile(path, o);
                }
            } catch (Throwable ignored) { }        // an unreadable file keeps its plain icon
            final Bitmap done = b;
            if (done != null) v.post(() -> {
                if (!path.equals(v.getTag())) return;
                v.clearColorFilter();
                v.setScaleType(ImageView.ScaleType.CENTER_CROP);
                v.setImageBitmap(done);
            });
        });
        return true;
    }
}
