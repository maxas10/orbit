package io.orbit.remote;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.graphics.*;
import android.hardware.display.*;
import android.media.*;
import android.media.projection.*;
import android.os.*;
import android.util.*;
import android.view.WindowManager;
import android.widget.Toast;
import java.io.*;
import java.util.concurrent.*;

public final class ScreenShare extends Service {
  static volatile boolean running;
  private MediaProjection projection;
  private VirtualDisplay display;
  private ImageReader frames;
  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private volatile boolean sending = false, closed = false;
  private Link.Session stream;
  private long sent;
  private String code;
  private final Handler main = new Handler(Looper.getMainLooper());

  @Override
  public IBinder onBind(Intent intent) {
    return null;
  }

  @Override
  public int onStartCommand(Intent intent, int flags, int id) {
    if (intent == null || "stop".equals(intent.getAction())) {
      stopSelf();
      return START_NOT_STICKY;
    }
    if (running) return START_NOT_STICKY;
    code = Link.code(this);
    playerOnly = intent.getBooleanExtra("player", false);
    status = "Waiting for Android capture…";
    lastFrame = SystemClock.elapsedRealtime();
    NotificationManager nm = getSystemService(NotificationManager.class);
    nm.createNotificationChannel(
        new NotificationChannel("sharing", "HUD sharing", NotificationManager.IMPORTANCE_LOW));
    PendingIntent stop =
        PendingIntent.getService(
            this,
            0,
            new Intent(this, ScreenShare.class).setAction("stop"),
            PendingIntent.FLAG_IMMUTABLE);
    Notification n =
        new Notification.Builder(this, "sharing")
            .setSmallIcon(R.drawable.cast)
            .setContentTitle("Sharing video with Orbit HUD")
            .setContentText("Tap to stop sharing")
            .setContentIntent(stop)
            .setOngoing(true)
            .addAction(new Notification.Action.Builder(null, "Stop", stop).build())
            .build();
    if (Build.VERSION.SDK_INT >= 29)
      startForeground(32, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
    else startForeground(32, n);
    try {
      projection =
          getSystemService(MediaProjectionManager.class)
              .getMediaProjection(Activity.RESULT_OK, intent.getParcelableExtra("grant"));
      projection.registerCallback(
          new MediaProjection.Callback() {
            @Override
            public void onStop() {
              stopSelf();
            }

            @Override
            public void onCapturedContentResize(int w, int h) {
              if (display != null && !closed) {
                try {
                  resize(w, h);
                } catch (RuntimeException e) {
                  fail("Could not resize the screen capture.");
                }
              }
            }

            @Override
            public void onCapturedContentVisibilityChanged(boolean shown) {
              visible = shown;
              if (!shown) latest = null;
            }
          },
          main);
      DisplayMetrics size = new DisplayMetrics();
      getSystemService(WindowManager.class).getDefaultDisplay().getRealMetrics(size);
      resize(size.widthPixels, size.heightPixels);
      active = this;
      running = true;
      main.postDelayed(heartbeat, 500);
    } catch (Exception error) {
      fail("Screen capture could not start. Grant Android sharing permission again.");
    }
    return START_NOT_STICKY;
  }

  static volatile boolean playerOnly;
  static volatile String status = "";
  static volatile RectF playerBounds;
  private boolean visible = true;
  private volatile String latest;
  // Only sample Orbit's own visible player window while projection consent is active.
  // Some Android renderers stop submitting virtual-display frames after an app switch.
  static ScreenShare active;
  private boolean copying;

  void refreshPlayer(android.view.Window window, android.view.View player) {
    if (closed
        || !visible
        || !playerOnly
        || playerBounds == null
        || copying
        || sending
        || SystemClock.elapsedRealtime() - lastCapture < 450
        || !player.isAttachedToWindow()) return;
    int[] origin = new int[2];
    player.getLocationInWindow(origin);
    Rect source =
        new Rect(
            origin[0], origin[1], origin[0] + player.getWidth(), origin[1] + player.getHeight());
    if (source.isEmpty()) return;
    float scale = Math.min(1f, 480f / Math.max(source.width(), source.height()));
    Bitmap image =
        Bitmap.createBitmap(
            Math.max(1, Math.round(source.width() * scale)),
            Math.max(1, Math.round(source.height() * scale)),
            Bitmap.Config.ARGB_8888);
    copying = true;
    try {
      android.view.PixelCopy.request(
          window,
          source,
          image,
          result -> {
            copying = false;
            if (closed
                || sending
                || playerBounds == null
                || !window.getDecorView().hasWindowFocus()
                || result != android.view.PixelCopy.SUCCESS) {
              image.recycle();
              return;
            }
            lastFrame = SystemClock.elapsedRealtime();
            sending = true;
            worker.execute(() -> send(image));
          },
          main);
    } catch (IllegalArgumentException e) {
      copying = false;
      image.recycle();
    }
  }

  private long lastFrame, lastCapture;
  private int retries;
  private int delivered;
  private int baseWidth, baseHeight, captureDpi;
  private long refreshed;

  private void resize(int w, int h) {
    if (w <= 0 || h <= 0) return;
    float ratio = Math.min(1f, (playerOnly ? 1080f : 480f) / Math.max(w, h));
    int width = Math.max(2, Math.round(w * ratio / 2) * 2),
        height = Math.max(2, Math.round(h * ratio / 2) * 2);
    if (frames != null && frames.getWidth() == width && frames.getHeight() == height) return;
    int dpi = Math.max(72, Math.round(getResources().getDisplayMetrics().densityDpi * ratio));
    captureDpi = dpi;
    baseWidth = width;
    baseHeight = height;
    attach(width, height, dpi);
  }

  private void attach(int width, int height, int dpi) {
    ImageReader old = frames;
    frames = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 3);
    frames.setOnImageAvailableListener(this::capture, main);
    if (display == null)
      display =
          projection.createVirtualDisplay(
              "Orbit",
              width,
              height,
              dpi,
              DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
              frames.getSurface(),
              null,
              main);
    else {
      display.resize(width, height, dpi);
      display.setSurface(frames.getSurface());
    }
    if (old != null) {
      old.setOnImageAvailableListener(null, null);
      old.close();
    }
  }

  private void capture(ImageReader reader) {
    if (closed || reader != frames) return;
    try (Image image = reader.acquireLatestImage()) {

      long now = SystemClock.elapsedRealtime();
      RectF bounds = playerOnly ? playerBounds : new RectF(0, 0, 1, 1);
      if (image == null || !visible || bounds == null || sending || now - sent < 100) return;
      int w = image.getWidth(), h = image.getHeight();
      int left = Math.max(0, Math.round(w * bounds.left)),
          top = Math.max(0, Math.round(h * bounds.top));
      int width = Math.min(w, Math.round(w * bounds.right)) - left;
      int height = Math.min(h, Math.round(h * bounds.bottom)) - top;
      if (width <= 0 || height <= 0) return;
      Image.Plane plane = image.getPlanes()[0];
      if (plane.getPixelStride() != 4)
        throw new IllegalStateException("Unsupported projection format");
      // A plane may omit the last row's padding. Copy just the visible RGBA bytes.
      java.nio.ByteBuffer src = plane.getBuffer();
      java.nio.ByteBuffer pixels = java.nio.ByteBuffer.allocate(width * height * 4);
      for (int row = 0; row < height; row++) {
        int offset = (top + row) * plane.getRowStride() + left * 4;
        src.limit(offset + width * 4).position(offset);
        pixels.put(src);
      }
      pixels.flip();
      Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
      bitmap.copyPixelsFromBuffer(pixels);
      sent = lastCapture = lastFrame = now;
      sending = true;
      worker.execute(() -> send(bitmap));
    } catch (RuntimeException e) {
      fail("Android could not read the shared screen. Try sharing the entire display.");
    }
  }

  private final Runnable heartbeat =
      new Runnable() {
        public void run() {
          if (closed) return;
          main.postDelayed(this, 500);
          if (!visible || (playerOnly && playerBounds == null)) {
            latest = null;
            return;
          }
          long now = SystemClock.elapsedRealtime();
          if (!sending && now - lastFrame >= 900) {
            capture(frames);
            if (sending) return;
            // A paused source or a resumed WebView can leave the surface without new buffers.
            // Reattach to the same virtual display, retaining the original capture consent.
            if (now - refreshed >= 3500 && display != null) {
              refreshed = now;
              try {
                boolean adjust = frames.getWidth() == baseWidth && frames.getHeight() == baseHeight;
                attach(
                    adjust ? baseWidth + 2 : baseWidth,
                    adjust ? baseHeight + 2 : baseHeight,
                    captureDpi);
                return;
              } catch (RuntimeException e) {
                fail("Android ended capture. Start sharing again.");
                return;
              }
            }
            if (latest != null) {
              sending = true;
              worker.execute(() -> send(null));
            } else if (SystemClock.elapsedRealtime() - lastFrame > 6000)
              status = "No frames yet. Check the screen selected in Android.";
          }
        }
      };

  private void send(Bitmap bitmap) {
    try {
      if (closed) return;
      if (bitmap != null) {
        float f = Math.min(1f, 480f / Math.max(bitmap.getWidth(), bitmap.getHeight()));
        Bitmap small =
            Bitmap.createScaledBitmap(
                bitmap,
                Math.max(1, Math.round(bitmap.getWidth() * f)),
                Math.max(1, Math.round(bitmap.getHeight() * f)),
                true);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        small.compress(Bitmap.CompressFormat.JPEG, 72, bytes);
        if (bytes.size() > 125000) {
          bytes.reset();
          small.compress(Bitmap.CompressFormat.JPEG, 44, bytes);
        }
        if (small != bitmap) small.recycle();
        latest = Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP);
      }
      String jpg = latest;
      if (jpg == null || closed) return;
      if (stream == null) stream = Link.Session.open(Link.prefs(this), code);
      if (closed) return;
      stream.post(Link.command("frame", "image", jpg));
      retries = 0;
      if (bitmap != null) delivered++;
      status =
          bitmap == null && SystemClock.elapsedRealtime() - lastFrame > 6000
              ? "No new frames from Android. If the screen is moving, stop and share again."
              : (playerOnly ? "Sending player to HUD" : "Sending screen to HUD")
                  + "  ·  "
                  + delivered
                  + (delivered == 1 ? " frame" : " frames");
    } catch (Exception e) {
      if (stream != null)
        try {
          stream.close();
        } catch (IOException ignored) {
        }
      stream = null;
      status = "Reconnecting to HUD…";
      if (++retries >= 3)
        main.post(() -> fail("Sharing stopped. Check Wi-Fi and the Pi receiver."));
    } finally {
      if (bitmap != null) bitmap.recycle();
      sending = false;
    }
  }

  private void fail(String why) {
    if (!closed) Toast.makeText(this, why, Toast.LENGTH_LONG).show();
    stopSelf();
  }

  @Override
  public void onDestroy() {
    active = null;
    running = false;
    closed = true;
    playerOnly = false;
    status = "";
    playerBounds = null;
    latest = null;
    main.removeCallbacks(heartbeat);
    if (display != null) display.release();
    if (frames != null) frames.close();
    if (projection != null) projection.stop();
    worker.execute(
        () -> {
          try {
            if (stream != null) stream.close();
          } catch (IOException ignored) {
          }
          if (code != null && !code.isEmpty())
            Link.send(Link.prefs(this), code, Link.command("end_video"), null);
        });
    worker.shutdown();
    stopForeground(STOP_FOREGROUND_REMOVE);
    super.onDestroy();
  }
}
