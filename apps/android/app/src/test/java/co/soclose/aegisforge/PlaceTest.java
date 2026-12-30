package co.soclose.aegisforge;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.drawable.ColorDrawable;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.ScrollView;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowEnvironment;

import java.util.ArrayList;
import java.util.List;

/**
 * Where a page stands: a door opens it at its top, another choice opens its detail at the top and
 * leaves the list where it is, folded (360 dp) and open (752 dp). The windows are low on purpose, so
 * that every page scrolls. No page of the app has a field to type in: the keyboard never opens.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class PlaceTest {

    private static final Class<?>[] PAGES = {MainActivity.class, CleanerActivity.class, BatteryActivity.class,
            TuneActivity.class, MenuActivity.class, AppsActivity.class, DuplicatesActivity.class, UpdaterActivity.class};

    @Before public void phone() {
        ShadowEnvironment.addExternalDir("card");
        PackageManager pm = RuntimeEnvironment.getApplication().getPackageManager();
        for (PackageInfo i : pm.getInstalledPackages(0)) Shadows.shadowOf(pm).setApplicationIcon(i.packageName, new ColorDrawable(0xFF888888));
    }

    private static <T extends View> List<T> all(View v, Class<T> c, List<T> out) {
        if (c.isInstance(v)) out.add(c.cast(v));
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) all(((ViewGroup) v).getChildAt(i), c, out);
        return out;
    }

    private static View root(BaseActivity a) { return a.getWindow().getDecorView(); }

    private static void settle(BaseActivity a) throws Exception {
        for (int i = 0; i < 10; i++) { Shadows.shadowOf(Looper.getMainLooper()).idle(); Thread.sleep(30); }
        View r = root(a);
        r.measure(View.MeasureSpec.makeMeasureSpec(r.getWidth(), View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(r.getHeight(), View.MeasureSpec.EXACTLY));
        r.layout(0, 0, r.getWidth(), r.getHeight());
        Shadows.shadowOf(Looper.getMainLooper()).idle();
    }

    /** The page's scrollers: the rail's holds the doors, and is not one. */
    private static List<ScrollView> scrollers(BaseActivity a) {
        List<ScrollView> out = new ArrayList<>();
        int rail = Math.round(121 * a.getResources().getDisplayMetrics().density);
        boolean wide = a.getResources().getConfiguration().screenWidthDp >= 600;
        for (ScrollView s : all(root(a), ScrollView.class, new ArrayList<>())) if (!wide || s.getWidth() > rail) out.add(s);
        return out;
    }

    private static int lower(BaseActivity a) {
        int sum = 0;
        for (ScrollView s : scrollers(a)) { s.scrollTo(0, 10_000); sum += s.getScrollY(); }
        return sum;
    }

    private static View door(BaseActivity a, int name) {
        String n = a.getString(name);
        for (View v : all(root(a), View.class, new ArrayList<>())) if (n.contentEquals(v.getContentDescription() == null ? "" : v.getContentDescription()) && v.hasOnClickListeners()) return v;
        throw new AssertionError("no door " + n);
    }

    @SuppressWarnings("unchecked")
    private void everyPage() throws Exception {
        int scrolled = 0;
        for (Class<?> p : PAGES) {
            ActivityController<? extends BaseActivity> c = Robolectric.buildActivity((Class<? extends BaseActivity>) p).setup();
            BaseActivity a = c.get();
            settle(a);
            for (ScrollView s : scrollers(a)) assertEquals(p.getSimpleName() + " opens", 0, s.getScrollY());
            assertTrue(p.getSimpleName() + " has a field: test the keyboard too", all(root(a), EditText.class, new ArrayList<>()).isEmpty());
            if (lower(a) > 0) scrolled++;
            c.newIntent(new Intent(a, p));                  // what a door sends to a page still open
            settle(a);
            for (ScrollView s : scrollers(a)) assertEquals(p.getSimpleName() + " opened again", 0, s.getScrollY());
            int left = lower(a);
            c.pause().resume();                             // Back to it
            settle(a);
            int now = 0;
            for (ScrollView s : scrollers(a)) now += s.getScrollY();
            assertEquals(p.getSimpleName() + " after Back", left, now);
            int[] names = {R.string.nav_home, R.string.nav_clean, R.string.nav_battery, R.string.nav_tune};
            if (a.door() < names.length) {
                door(a, names[a.door()]).performClick();    // the lit door
                for (int i = 0; i < 20; i++) settle(a);
                for (ScrollView s : scrollers(a)) assertEquals(p.getSimpleName() + ", lit door", 0, s.getScrollY());
            }
            c.pause().stop().destroy();
        }
        assertTrue("only " + scrolled + " pages scroll: the test proves nothing", scrolled >= 5);
    }

    @Test @Config(qualifiers = "w360dp-h400dp") public void folded() throws Exception { everyPage(); }
    @Test @Config(qualifiers = "w752dp-h300dp") public void open() throws Exception { everyPage(); }

    @Test @Config(qualifiers = "w752dp-h240dp") public void anotherChoiceOpensItsDetailAtTheTop() throws Exception {
        MainActivity a = Robolectric.buildActivity(MainActivity.class).setup().get();
        for (int i = 0; i < 40 && scrollers(a).size() < 2; i++) settle(a);
        for (int i = 0; i < 20; i++) settle(a);             // the check runs in its thread
        ScrollView list = scrollers(a).get(0), detail = scrollers(a).get(1);
        tile(a, R.string.part_health).performClick();
        settle(a);
        list.scrollTo(0, 40); detail.scrollTo(0, 60);
        assertTrue("both scroll", list.getScrollY() == 40 && detail.getScrollY() > 0);
        tile(a, R.string.cat_battery).performClick();
        settle(a);
        assertEquals("the detail", 0, detail.getScrollY());
        assertEquals("the list", 40, list.getScrollY());
    }

    private static View tile(MainActivity a, int name) {
        String n = a.getString(name) + ", ";
        for (View v : all(root(a), View.class, new ArrayList<>())) if (v.getContentDescription() != null && v.getContentDescription().toString().startsWith(n)) return v;
        throw new AssertionError("no part " + n);
    }
}
