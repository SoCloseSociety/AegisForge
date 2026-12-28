package co.soclose.aegisforge;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Environment;

import java.io.File;

import co.soclose.aegisforge.clean.JunkScanner;
import co.soclose.aegisforge.clean.ScanResult;

/**
 * Shared background check: scan shared storage and, if junk crosses the
 * threshold, post ONE notification that opens the cleaner. Used by the periodic
 * Smart Cleaning job and by the daily scheduled alarm. Notify only -- it never
 * deletes. Safe to call on a background thread.
 */
public final class JunkNotifier {
    private JunkNotifier() {}

    static final String CHANNEL = "aegis_smart";
    static final int NOTIF_ID = 4712;

    public static boolean hasStorageAccess(Context ctx) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return ctx.checkSelfPermission(android.Manifest.permission.READ_EXTERNAL_STORAGE)
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    public static void scanAndNotify(Context ctx) {
        if (!hasStorageAccess(ctx)) return;
        try {
            File root = Environment.getExternalStorageDirectory();
            ScanResult res = JunkScanner.scan(root, null);
            if (res.totalBytes() >= SmartClean.THRESHOLD_BYTES) {
                notify(ctx, res.totalBytes(), res.totalCount());
            }
        } catch (Throwable ignored) {
        }
    }

    private static void notify(Context ctx, long bytes, int count) {
        NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        // creating it again only refreshes the visible name; the user's own settings are kept
        NotificationChannel ch = new NotificationChannel(CHANNEL,
                ctx.getString(R.string.notif_channel), NotificationManager.IMPORTANCE_DEFAULT);
        ch.setDescription(ctx.getString(R.string.notif_channel_desc));
        nm.createNotificationChannel(ch);
        Intent open = new Intent(ctx, MainActivity.class)
                .putExtra("open_cleaner", true)
                .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(ctx, 0, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        String text = ctx.getResources().getQuantityString(R.plurals.notif_junk_text, count, count);
        Notification n = new Notification.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_notif)
                .setColor(0xFFFF7A1A)
                .setContentTitle(ctx.getString(R.string.notif_junk_title, Health.humanBytes(bytes)))
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setCategory(Notification.CATEGORY_RECOMMENDATION)
                .setOnlyAlertOnce(true)
                .setTimeoutAfter(60 * 60 * 1000L)   // gone by itself after an hour
                .setAutoCancel(true)
                .setContentIntent(pi)
                .addAction(new Notification.Action.Builder(
                        android.graphics.drawable.Icon.createWithResource(ctx, R.drawable.ic_notif),
                        ctx.getString(R.string.notif_junk_action), pi).build())
                .build();
        nm.notify(NOTIF_ID, n);
    }
}
