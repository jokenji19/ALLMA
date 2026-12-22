package org.allma.direct;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.SystemClock;
import android.util.Base64;
import android.util.DisplayMetrics;
import java.io.ByteArrayOutputStream;

/** A consented projection with one recent frame in memory. */
public final class DirectCaptureService extends Service {
    private static final String CHANNEL = "allma_direct";
    private static final String STOP = "org.allma.direct.STOP";
    private static final int NOTICE = 4078;
    private static volatile String status = "idle";
    private static volatile Frame latest;
    private HandlerThread captureThread;
    private Handler worker;
    private MediaProjection projection;
    private VirtualDisplay display;
    private ImageReader reader;
    private long acceptedAt = -1000;

    private static final class Frame {
        final byte[] jpeg;
        final long time;
        Frame(byte[] jpeg, long time) { this.jpeg = jpeg; this.time = time; }
    }

    public static void startCapture(Context context, int resultCode, Intent data) {
        latest = null;
        status = "starting";
        Intent start = new Intent(context, DirectCaptureService.class)
                .putExtra("result", resultCode).putExtra("consent", data);
        try {
            if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(start);
            else context.startService(start);
        } catch (RuntimeException error) {
            status = "unavailable";
            throw error;
        }
    }

    public static void stopCapture(Context context) {
        status = "idle";
        latest = null;
        context.stopService(new Intent(context, DirectCaptureService.class));
    }

    public static String state() { return status; }

    public static String snapshot() {
        Frame frame = latest;
        if (!"active".equals(status) || frame == null) return "";
        return Base64.encodeToString(frame.jpeg, Base64.NO_WRAP);
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (projection != null) return START_NOT_STICKY;
        try {
            Notification notice = notice();
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTICE, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
            } else {
                startForeground(NOTICE, notice);
            }
            Intent consent = intent.getParcelableExtra("consent");
            if (consent == null) throw new IllegalStateException("missing consent");
            MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
            projection = manager.getMediaProjection(intent.getIntExtra("result", 0), consent);
            if (projection == null) throw new IllegalStateException("no projection");
            captureThread = new HandlerThread("ALLMA-Diretta");
            captureThread.start();
            worker = new Handler(captureThread.getLooper());
            projection.registerCallback(new MediaProjection.Callback() {
                @Override public void onStop() { stopSelf(); }
                @Override public void onCapturedContentResize(int width, int height) {
                    resize(width, height);
                }
            }, new Handler(getMainLooper()));
            DisplayMetrics metrics = getResources().getDisplayMetrics();
            int[] size = dimensions(metrics.widthPixels, metrics.heightPixels);
            reader = newReader(size[0], size[1]);
            display = projection.createVirtualDisplay("ALLMA Diretta", size[0], size[1],
                    metrics.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    reader.getSurface(), null, worker);
            status = "active";
        } catch (RuntimeException error) {
            android.util.Log.w("ALLMA-Diretta", "Projection unavailable", error);
            status = "unavailable";
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private Notification notice() {
        Notification.Builder builder;
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager.class).createNotificationChannel(
                    new NotificationChannel(CHANNEL, "Diretta ALLMA", NotificationManager.IMPORTANCE_LOW));
            builder = new Notification.Builder(this, CHANNEL);
        } else builder = new Notification.Builder(this);
        Intent stop = new Intent(this, DirectCaptureService.class).setAction(STOP);
        PendingIntent stopAction = PendingIntent.getService(this, 0, stop,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return builder.setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentTitle("Diretta ALLMA")
                .setContentText("Condivisione schermo attiva sul Galaxy")
                .setOngoing(true).addAction(0, "Interrompi", stopAction).build();
    }

    private static int[] dimensions(int width, int height) {
        float scale = Math.min(1f, 960f / Math.max(width, height));
        return new int[] {Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))};
    }

    private ImageReader newReader(int width, int height) {
        ImageReader next = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2);
        next.setOnImageAvailableListener(this::receive, worker);
        return next;
    }

    private void resize(int width, int height) {
        if (display == null || worker == null || width < 1 || height < 1) return;
        int[] size = dimensions(width, height);
        if (reader.getWidth() == size[0] && reader.getHeight() == size[1]) return;
        ImageReader previous = reader;
        ImageReader next = newReader(size[0], size[1]);
        try {
            display.resize(size[0], size[1], getResources().getDisplayMetrics().densityDpi);
            display.setSurface(next.getSurface());
            latest = null;
            reader = next;
            worker.post(previous::close);
        } catch (RuntimeException error) {
            next.close();
            android.util.Log.w("ALLMA-Diretta", "Resize failed", error);
            stopSelf();
        }
    }

    private void receive(ImageReader source) {
        try (Image image = source.acquireLatestImage()) {
            long now = SystemClock.elapsedRealtime();
            if (image == null || source != reader || !"active".equals(status)
                    || (latest != null && now - acceptedAt < 1000)) return;
            Image.Plane plane = image.getPlanes()[0];
            int strideWidth = plane.getRowStride() / plane.getPixelStride();
            Bitmap padded = Bitmap.createBitmap(strideWidth, image.getHeight(), Bitmap.Config.ARGB_8888);
            Bitmap cropped = padded;
            try {
                padded.copyPixelsFromBuffer(plane.getBuffer());
                cropped = Bitmap.createBitmap(padded, 0, 0, image.getWidth(), image.getHeight());
                ByteArrayOutputStream output = new ByteArrayOutputStream();
                if (cropped.compress(Bitmap.CompressFormat.JPEG, 82, output) && source == reader
                        && "active".equals(status)) {
                    latest = new Frame(output.toByteArray(), now);
                    acceptedAt = now;
                }
            } finally {
                if (cropped != padded) cropped.recycle();
                padded.recycle();
            }
        } catch (RuntimeException error) {
            android.util.Log.w("ALLMA-Diretta", "Frame unavailable", error);
        }
    }

    @Override public void onDestroy() {
        latest = null;
        if (!"unavailable".equals(status)) status = "idle";
        if (display != null) { display.release(); display = null; }
        ImageReader previous = reader;
        reader = null;
        if (worker != null && previous != null) worker.post(previous::close);
        if (projection != null) { projection.stop(); projection = null; }
        if (captureThread != null) captureThread.quitSafely();
        stopForeground(true);
        super.onDestroy();
    }
}
