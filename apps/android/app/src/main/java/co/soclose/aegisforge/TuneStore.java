package co.soclose.aegisforge;

import android.content.ContentResolver;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.provider.Settings;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Android's side of {@link Tune}: the settings tables, the list file and the saved originals. */
final class TuneStore implements Tune.Store, Tune.Journal {
    private static final String KEY = "saved";
    private final Context c;

    TuneStore(Context c) { this.c = c.getApplicationContext(); }

    List<Tune.Step> plan() {
        try (InputStream in = c.getAssets().open("phone_settings.json")) {
            java.io.ByteArrayOutputStream buf = new java.io.ByteArrayOutputStream();
            byte[] b = new byte[8192];
            for (int n; (n = in.read(b)) > 0; ) buf.write(b, 0, n);
            return Tune.plan(Tune.parse(new String(buf.toByteArray(), StandardCharsets.UTF_8)), Build.MANUFACTURER, this);
        } catch (Exception e) {
            throw new IllegalStateException(e);     // our own file: cannot be missing
        }
    }

    @Override public String get(String ns, String key) {
        ContentResolver r = c.getContentResolver();
        switch (ns) {
            case "system": return Settings.System.getString(r, key);
            case "secure": return Settings.Secure.getString(r, key);
            default: return Settings.Global.getString(r, key);
        }
    }

    @Override public void put(String ns, String key, String v) {
        ContentResolver r = c.getContentResolver();
        switch (ns) {
            case "system": Settings.System.putString(r, key, v); break;
            case "secure": Settings.Secure.putString(r, key, v); break;
            default: Settings.Global.putString(r, key, v);
        }
    }

    @Override public boolean canWrite(String ns) {
        return "system".equals(ns) ? Settings.System.canWrite(c) : hasFullRight();
    }

    /** Given once from a computer (aegis phone --allow-app); Android has no screen for it. */
    boolean hasFullRight() {
        return c.checkSelfPermission(android.Manifest.permission.WRITE_SECURE_SETTINGS)
                == PackageManager.PERMISSION_GRANTED;
    }

    @Override public Map<String, String> load() {
        Map<String, String> m = new LinkedHashMap<>();
        try {
            JSONObject o = new JSONObject(prefs().getString(KEY, "{}"));
            for (Iterator<String> it = o.keys(); it.hasNext(); ) {
                String k = it.next();
                m.put(k, o.isNull(k) ? null : o.getString(k));
            }
        } catch (JSONException ignored) { }
        return m;
    }

    @Override public void save(Map<String, String> m) {
        JSONObject o = new JSONObject();
        try {
            for (Map.Entry<String, String> e : m.entrySet())
                o.put(e.getKey(), e.getValue() == null ? JSONObject.NULL : e.getValue());
        } catch (JSONException ignored) { }
        prefs().edit().putString(KEY, o.toString()).commit();   // on disk before anything is written
    }

    private SharedPreferences prefs() { return c.getSharedPreferences("aegis_tune", Context.MODE_PRIVATE); }
}
