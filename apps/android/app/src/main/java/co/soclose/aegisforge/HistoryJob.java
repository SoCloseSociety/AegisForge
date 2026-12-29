package co.soclose.aegisforge;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** One reading every 15 minutes, for the curves. It takes a few milliseconds, never wakes
 *  the phone up by itself and sends nothing anywhere. */
public class HistoryJob extends JobService {
    private static final int ID = 4714;

    static void arm(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (js == null || js.getPendingJob(ID) != null) return;
        js.schedule(new JobInfo.Builder(ID, new ComponentName(c, HistoryJob.class))
                .setPeriodic(15 * 60 * 1000L).setPersisted(true).build());
    }

    @Override public boolean onStartJob(JobParameters p) {
        new Thread(() -> {
            try { History.record(this, DeviceStats.read(this), BatteryReader.read(this)); }
            finally { jobFinished(p, false); }
        }, "aegis-history").start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) { return false; }
}
