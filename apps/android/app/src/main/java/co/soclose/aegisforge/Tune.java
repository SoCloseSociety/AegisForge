package co.soclose.aegisforge;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * The phone's settings, as a plan of small steps: what it is, what it should be, why, and
 * who can change it. The list is data, the same file as the desktop `aegis phone` command.
 * No Android type here: the store does the reading and writing, so all of this is tested.
 */
public final class Tune {
    private Tune() {}

    public enum State { OK, FIX, CHOICE, UNREAD }

    /** Where settings are read and written. */
    public interface Store {
        /** The value, null if the phone never set it. Throws if an app may not read it. */
        String get(String ns, String key);
        /** Null removes the value. Returns without error even when the phone ignores it. */
        void put(String ns, String key, String value);
        boolean canWrite(String ns);
    }

    /** The originals, kept until they are put back. */
    public interface Journal {
        Map<String, String> load();
        void save(Map<String, String> m);
    }

    public static final class Item {
        public String id, group, ns, target, absent, brand, open, titleEn, titleFr, whyEn, whyFr;
        public boolean recommended;
        public final List<String> keys = new ArrayList<>(), ok = new ArrayList<>();
        public int max = -1;
        String ifNs, ifKey, ifValue;
    }

    public static final class Step {
        public final Item item;
        public final State state;
        public final Map<String, String> now;
        /** This app may change it right now, without opening the settings. */
        public final boolean auto;
        Step(Item i, State s, Map<String, String> now, boolean auto) {
            this.item = i; this.state = s; this.now = now; this.auto = auto;
        }
    }

    public static List<Item> parse(String json) throws JSONException {
        List<Item> out = new ArrayList<>();
        JSONArray all = new JSONObject(json).getJSONArray("items");
        for (int n = 0; n < all.length(); n++) {
            JSONObject o = all.getJSONObject(n);
            Item i = new Item();
            i.id = o.getString("id"); i.group = o.getString("group"); i.ns = o.getString("ns");
            i.absent = o.getString("absent");
            i.recommended = "recommended".equals(o.getString("level"));
            i.target = o.has("target") ? o.getString("target") : null;
            i.brand = o.has("brand") ? o.getString("brand") : null;
            i.open = o.has("open") ? o.getString("open") : null;
            i.max = o.has("max") ? o.getInt("max") : -1;
            i.titleEn = o.getJSONObject("title").getString("en"); i.titleFr = o.getJSONObject("title").getString("fr");
            i.whyEn = o.getJSONObject("why").getString("en"); i.whyFr = o.getJSONObject("why").getString("fr");
            JSONArray k = o.getJSONArray("keys");
            for (int j = 0; j < k.length(); j++) i.keys.add(k.getString(j));
            if (o.has("ok")) {
                JSONArray g = o.getJSONArray("ok");
                for (int j = 0; j < g.length(); j++) i.ok.add(g.getString(j));
            }
            if (o.has("only_if")) {
                JSONObject c = o.getJSONObject("only_if");
                i.ifNs = c.getString("ns"); i.ifKey = c.getString("key"); i.ifValue = c.getString("value");
            }
            out.add(i);
        }
        return out;
    }

    /** TRUE good, FALSE not good, null = says nothing on this phone. */
    static Boolean good(Item i, String v) {
        if (v == null) return "ok".equals(i.absent) ? Boolean.TRUE : "unset".equals(i.absent) ? Boolean.FALSE : null;
        if (i.max >= 0) {
            try { int n = Integer.parseInt(v); return n >= 0 && n <= i.max; }
            catch (NumberFormatException e) { return null; }
        }
        return i.ok.contains(v);
    }

    public static List<Step> plan(List<Item> items, String brand, Store st) {
        List<Step> out = new ArrayList<>();
        for (Item i : items) {
            if (i.brand != null && !i.brand.equalsIgnoreCase(brand)) continue;
            Map<String, String> now = new LinkedHashMap<>();
            State state;
            try {
                if (i.ifKey != null && !i.ifValue.equals(st.get(i.ifNs, i.ifKey))) continue;
                boolean known = false, bad = false, any = false;
                for (String k : i.keys) {
                    String v = st.get(i.ns, k);
                    now.put(k, v);
                    any |= v != null;
                    Boolean g = good(i, v);
                    known |= g != null;
                    bad |= Boolean.FALSE.equals(g);
                }
                if (!known && !any) continue;          // not on this phone
                state = !known ? State.UNREAD : !bad ? State.OK : i.recommended ? State.FIX : State.CHOICE;
            } catch (RuntimeException e) {             // Android keeps this one from apps
                state = State.UNREAD;
                now.clear();
            }
            boolean auto = i.target != null && !now.isEmpty() && st.canWrite(i.ns);
            out.add(new Step(i, state, now, auto));
        }
        return out;
    }

    public static int toFix(List<Step> steps) {
        int n = 0;
        for (Step s : steps) if (s.state == State.FIX) n++;
        return n;
    }

    /** Save the original, write, read again. True only if the phone really kept it. */
    public static boolean apply(Step s, Store st, Journal j) {
        if (s.item.target == null || s.now.isEmpty()) return false;
        Map<String, String> saved = j.load();
        for (Map.Entry<String, String> e : s.now.entrySet()) {
            String full = s.item.ns + "/" + e.getKey();
            if (!saved.containsKey(full)) saved.put(full, e.getValue());   // the first value ever seen wins
        }
        j.save(saved);
        boolean ok = true;
        for (String k : s.item.keys) ok &= write(st, s.item.ns, k, s.item.target);
        return ok;
    }

    /** Put every original back; what fails stays in the journal. Returns how many failed. */
    public static int undo(Store st, Journal j) {
        Map<String, String> saved = j.load(), left = new LinkedHashMap<>();
        for (Map.Entry<String, String> e : saved.entrySet()) {
            int cut = e.getKey().indexOf('/');
            if (!write(st, e.getKey().substring(0, cut), e.getKey().substring(cut + 1), e.getValue()))
                left.put(e.getKey(), e.getValue());
        }
        j.save(left);
        return left.size();
    }

    private static boolean write(Store st, String ns, String key, String value) {
        try {
            st.put(ns, key, value);
            String v = st.get(ns, key);
            return value == null ? v == null : value.equals(v);
        } catch (RuntimeException e) {
            return false;
        }
    }
}
