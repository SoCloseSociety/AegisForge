package co.soclose.aegisforge.clean;

import co.soclose.aegisforge.R;

/**
 * The kinds of cleanable junk AegisForge recognises in shared storage. Each is
 * regenerable or disposable by nature; nothing here touches another app's data
 * (Android/data and Android/obb are OS-restricted and skipped outright).
 */
public enum JunkCategory {
    TEMP_LOG(R.string.junk_temp),
    THUMBNAILS(R.string.junk_thumbs),
    OLD_APK(R.string.junk_apk),
    EMPTY_DIR(R.string.junk_empty),
    CRASH_LOG(R.string.junk_crash);

    /** A string resource: the words exist in two languages. */
    public final int label;

    /** Android makes these again, or they are empty: safe to tick for the user. An old
     *  installer or a .bak may be kept on purpose, so those are shown but not ticked. */
    public boolean safe() { return this == THUMBNAILS || this == EMPTY_DIR || this == CRASH_LOG; }

    JunkCategory(int label) {
        this.label = label;
    }
}
