package co.soclose.aegisforge;

import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.provider.MediaStore;

/** What fills the storage. Your files come from Android's own index; the rest is apps and
 *  the system, by subtraction, and it is named that way. */
final class StorageMap {
    static final int PHOTOS = 0, VIDEOS = 1, MUSIC = 2, FILES = 3, APPS = 4, N = 5;
    static final int[] NAMES = {R.string.sm_photos, R.string.sm_videos, R.string.sm_music, R.string.sm_files, R.string.sm_apps};
    static final int[] COLORS = {R.color.series_1, R.color.series_2, R.color.series_3, R.color.series_4, R.color.series_5};
    final long[] bytes = new long[N];
    long total;

    /** Android's media types: 1 picture, 2 sound, 3 video; anything else is a plain file. */
    static int slot(int mediaType) {
        return mediaType == 1 ? PHOTOS : mediaType == 2 ? MUSIC : mediaType == 3 ? VIDEOS : FILES;
    }

    /** Apps and system = used minus your files, never below zero. */
    void finish(long used, long total) {
        this.total = total;
        long mine = 0;
        for (int i = 0; i < APPS; i++) mine += bytes[i];
        bytes[APPS] = Math.max(0, used - mine);
    }

    /** Null when the files cannot be read. */
    static StorageMap read(Context c, Snapshot s) {
        if (s.storageTotalBytes <= 0) return null;
        StorageMap m = new StorageMap();
        Uri u = MediaStore.Files.getContentUri("external");
        String[] cols = {MediaStore.Files.FileColumns.MEDIA_TYPE, MediaStore.Files.FileColumns.SIZE};
        try (Cursor q = c.getContentResolver().query(u, cols, null, null, null)) {
            if (q == null) return null;
            while (q.moveToNext()) m.bytes[slot(q.getInt(0))] += Math.max(0, q.getLong(1));
        } catch (RuntimeException e) { return null; }
        m.finish(s.storageTotalBytes - s.storageFreeBytes, s.storageTotalBytes);
        return m;
    }
}
