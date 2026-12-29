package co.soclose.aegisforge;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.Test;

import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** The settings plan, with the real list the app ships. */
public class TuneTest {

    static final class Phone implements Tune.Store, Tune.Journal {
        final Map<String, String> s = new HashMap<>();
        Map<String, String> journal = new HashMap<>();
        final Set<String> stuck = new HashSet<>(), secret = new HashSet<>();
        boolean allowed = true;
        int writes;
        public String get(String ns, String k) {
            if (secret.contains(k)) throw new SecurityException(k);
            return s.get(ns + "/" + k);
        }
        public void put(String ns, String k, String v) {
            writes++;
            if (stuck.contains(k)) return;
            if (v == null) s.remove(ns + "/" + k); else s.put(ns + "/" + k, v);
        }
        public boolean canWrite(String ns) { return allowed; }
        public Map<String, String> load() { return new java.util.LinkedHashMap<>(journal); }
        public void save(Map<String, String> m) { journal = m; }
    }

    private List<Tune.Item> items;
    private final Phone p = new Phone();

    @Before public void load() throws Exception {
        items = Tune.parse(new String(Files.readAllBytes(Paths.get("src/main/assets/phone_settings.json")), "UTF-8"));
    }

    private Tune.Step step(String id) {
        for (Tune.Step s : Tune.plan(items, "samsung", p)) if (s.item.id.equals(id)) return s;
        return null;
    }

    @Test public void the_list_is_read_and_every_target_is_a_good_value() {
        assertTrue(items.size() >= 15);
        for (Tune.Item i : items) if (i.target != null) assertEquals(i.id, Boolean.TRUE, Tune.good(i, i.target));
    }

    @Test public void planning_never_writes() {
        p.s.put("global/stay_on_while_plugged_in", "15");
        assertEquals(Tune.State.FIX, step("stay_awake").state);
        assertEquals(0, p.writes);
    }

    @Test public void absent_is_left_out_or_the_default() {
        assertNull(step("charge_limit"));
        assertEquals(Tune.State.OK, step("adaptive_battery").state);
        assertEquals(Tune.State.CHOICE, step("animations").state);
    }

    @Test public void samsung_settings_stay_on_samsung() {
        p.s.put("global/protect_battery", "0");
        assertEquals(Tune.State.FIX, step("charge_limit").state);
        assertFalse(step("charge_limit").auto);          // by hand: no value to write
        for (Tune.Step s : Tune.plan(items, "Google", p)) assertFalse("samsung".equals(s.item.brand));
    }

    @Test public void a_setting_android_hides_is_unread_never_good() {
        p.secret.add("stay_on_while_plugged_in");
        assertEquals(Tune.State.UNREAD, step("stay_awake").state);
        assertFalse(step("stay_awake").auto);
    }

    @Test public void apply_checks_and_undo_restores_exactly() {
        p.s.put("global/stay_on_while_plugged_in", "15");
        p.s.put("global/window_animation_scale", "1");
        Map<String, String> before = new HashMap<>(p.s);
        assertTrue(Tune.apply(step("stay_awake"), p, p));
        assertTrue(Tune.apply(step("animations"), p, p));
        assertEquals("0", p.s.get("global/stay_on_while_plugged_in"));
        assertEquals("0.5", p.s.get("global/animator_duration_scale"));
        assertEquals(0, Tune.undo(p, p));
        assertEquals(before, p.s);
        assertTrue(p.journal.isEmpty());
    }

    @Test public void a_phone_that_keeps_its_value_is_not_done() {
        p.s.put("system/screen_off_timeout", "600000");
        p.stuck.add("screen_off_timeout");
        assertFalse(Tune.apply(step("screen_timeout"), p, p));
    }

    @Test public void what_cannot_be_put_back_stays_written_down() {
        p.s.put("global/stay_on_while_plugged_in", "15");
        Tune.apply(step("stay_awake"), p, p);
        p.stuck.add("stay_on_while_plugged_in");
        assertEquals(1, Tune.undo(p, p));
        assertEquals("15", p.journal.get("global/stay_on_while_plugged_in"));
    }
}
