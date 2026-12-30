package io.github.thepotentialdropout.tradingbot;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.net.*;
import android.os.*;
import java.text.DateFormat;
import java.util.Date;

/** Keeps checking while the screen is off. An alarm wakes the phone every 5 minutes in market hours, every 15 otherwise. */
public class WatchService extends Service {
    private ConnectivityManager.NetworkCallback online;
    private long last;

    static void start(Context c) {
        if (new Store(c).watching()) c.startForegroundService(new Intent(c, WatchService.class));
    }

    @Override public IBinder onBind(Intent i) { return null; }

    private void show() {
        Checker.channels(this);
        Store s = new Store(this);
        long at = s.p.getLong("checked", 0);
        Notification n = new Notification.Builder(this, Checker.RUNNING).setSmallIcon(R.drawable.ic_up).setOngoing(true)
                .setContentTitle(s.t("running", s.stocks().size()))
                .setContentText(at == 0 ? "" : s.t("checked", DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date(at))))
                .setContentIntent(Checker.opens(this)).build();
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, n);
    }

    private PendingIntent again() {
        return PendingIntent.getForegroundService(this, 0, new Intent(this, WatchService.class), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    @Override public void onCreate() {
        super.onCreate();
        online = new ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(Network n) { check(false); }  // back online: catch up at once
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(online);
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        show();
        if (!new Store(this).watching()) {
            stopSelf();
            return START_NOT_STICKY;
        }
        next(5);  // set first, so a crash or a kill during the check does not end the watch
        check(true);
        return START_STICKY;
    }

    private void next(int minutes) {
        getSystemService(AlarmManager.class).setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + minutes * 60_000L, again());
    }

    private synchronized void check(boolean due) {
        long now = SystemClock.elapsedRealtime();
        if (now - last < (due ? 20_000 : 60_000) && last != 0) return;
        last = now;
        PowerManager.WakeLock awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "TradingBot:check");
        awake.acquire(180_000);
        Checker.WORK.execute(() -> {
            try {
                Checker.run(this);
                if (new Store(this).watching()) {
                    next(Checker.anyOpen ? 5 : 15);
                    show();
                }
            } finally {
                if (awake.isHeld()) awake.release();
            }
        });
    }

    @Override public void onDestroy() {
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(online);
        if (!new Store(this).watching()) getSystemService(AlarmManager.class).cancel(again());
        super.onDestroy();
    }
}
