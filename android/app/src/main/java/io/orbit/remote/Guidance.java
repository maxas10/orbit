package io.orbit.remote;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.hardware.*;
import android.location.*;
import android.os.*;
import android.widget.Toast;
import java.io.*;
import java.net.URL;
import java.util.Locale;
import java.util.concurrent.*;
import javax.net.ssl.HttpsURLConnection;
import org.json.*;

public final class Guidance extends Service implements LocationListener, SensorEventListener {
  static volatile boolean running;
  static boolean coordinates, weather;

  static boolean gpsActive() {
    return coordinates || weather;
  }

  volatile int generation;
  long nextWeather;
  boolean waitingForFix;
  static String gpsStatus = "";
  static final long FIX_LIFETIME_MS = 5000;
  boolean offline;
  final Handler main = new Handler(Looper.getMainLooper());
  final ExecutorService worker = Executors.newSingleThreadExecutor();
  LocationManager gps;
  SensorManager sensors;
  Location fix;
  double[][] line;
  String destination, mode, apiKey, code;
  double north = Double.NaN, declination, bearing;
  int remaining, segment;
  long lastSend, lastFix;
  boolean loading, busy, valid;
  volatile boolean closed;

  public IBinder onBind(Intent i) {
    return null;
  }

  public int onStartCommand(Intent i, int flags, int id) {
    if (i == null || "stop".equals(i.getAction())) {
      stopSelf();
      return START_NOT_STICKY;
    }
    boolean showCoordinates = "coordinates".equals(i.getAction());
    boolean showWeather = "weather".equals(i.getAction());
    if (running) {
      if (!gpsActive() || !(showCoordinates || showWeather) || !code.equals(Link.code(this)))
        return START_NOT_STICKY;
      generation++;
      clearHud();
      main.removeCallbacks(tick);
      gps.removeUpdates(this);
      busy = offline = false;
      nextWeather = lastSend = 0;
    }
    code = Link.code(this);
    coordinates = showCoordinates;
    weather = showWeather;
    gpsStatus = "Searching for GPS…";
    destination = i.getStringExtra("destination");
    mode = i.getStringExtra("mode");
    apiKey = i.getStringExtra("key");
    if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
        != PackageManager.PERMISSION_GRANTED) {
      finishGuide("Allow precise location for GPS.");
      return START_NOT_STICKY;
    }
    NotificationManager nm = getSystemService(NotificationManager.class);
    nm.createNotificationChannel(
        new NotificationChannel("route", "GPS and directions", NotificationManager.IMPORTANCE_LOW));
    PendingIntent stop =
        PendingIntent.getService(
            this,
            19,
            new Intent(this, Guidance.class).setAction("stop"),
            PendingIntent.FLAG_IMMUTABLE);
    Notification n =
        new Notification.Builder(this, "route")
            .setSmallIcon(R.drawable.map)
            .setContentTitle(
                weather
                    ? "Orbit • GPS weather"
                    : coordinates ? "Orbit • GPS coordinates" : "Orbit • Google Maps route")
            .setContentText(
                code.isEmpty()
                    ? "Using GPS on this phone. Tap to stop."
                    : "Using GPS for your HUD. Tap to stop.")
            .setOngoing(true)
            .setContentIntent(stop)
            .build();
    if (Build.VERSION.SDK_INT >= 29)
      startForeground(41, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
    else startForeground(41, n);
    gps = getSystemService(LocationManager.class);
    running = true;
    if (!gps.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
      finishGuide("Turn on GPS and try again.");
      return START_NOT_STICKY;
    }
    if (!gpsActive()) {
      sensors = getSystemService(SensorManager.class);
      sensors.registerListener(
          this,
          sensors.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR),
          SensorManager.SENSOR_DELAY_UI);
    }
    gps.requestLocationUpdates(LocationManager.GPS_PROVIDER, weather ? 30000 : 800, 0, this);
    main.post(tick);
    return START_NOT_STICKY;
  }

  void finishGuide(String why) {
    if (!closed) Toast.makeText(this, why, Toast.LENGTH_LONG).show();
    stopSelf();
  }

  public void onLocationChanged(Location l) {
    if (closed || (!gpsActive() && l.getAccuracy() > 40)) return;
    fix = l;
    lastFix = l.getElapsedRealtimeNanos() / 1000000;
    if (gpsActive()) return;
    declination =
        new GeomagneticField(
                (float) l.getLatitude(),
                (float) l.getLongitude(),
                (float) l.getAltitude(),
                System.currentTimeMillis())
            .getDeclination();
    if (line != null) {
      updateTarget();
      return;
    }
    if (loading) return;
    loading = true;
    worker.execute(
        () -> {
          try {
            double[][] route = loadRoute(l);
            main.post(
                () -> {
                  if (!closed) {
                    line = route;
                    updateTarget();
                  }
                });
          } catch (Exception error) {
            main.post(
                () ->
                    finishGuide(
                        "No Google route. Check the destination, Routes API key and network."));
          } finally {
            apiKey = null;
          }
        });
  }

  double[][] loadRoute(Location l) throws Exception {
    JSONObject origin =
        new JSONObject()
            .put(
                "location",
                new JSONObject()
                    .put(
                        "latLng",
                        new JSONObject()
                            .put("latitude", l.getLatitude())
                            .put("longitude", l.getLongitude())));
    JSONObject req =
        new JSONObject()
            .put("origin", origin)
            .put("destination", new JSONObject().put("address", destination))
            .put("travelMode", mode)
            .put("polylineEncoding", "GEO_JSON_LINESTRING")
            .put("polylineQuality", "HIGH_QUALITY");
    HttpsURLConnection conn =
        (HttpsURLConnection)
            new URL("https://routes.googleapis.com/directions/v2:computeRoutes").openConnection();
    try {
      conn.setConnectTimeout(10000);
      conn.setReadTimeout(15000);
      conn.setInstanceFollowRedirects(false);
      conn.setDoOutput(true);
      conn.setRequestProperty("Content-Type", "application/json");
      conn.setRequestProperty("X-Goog-Api-Key", apiKey);
      conn.setRequestProperty("X-Goog-FieldMask", "routes.polyline.geoJsonLinestring");
      try (OutputStream out = conn.getOutputStream()) {
        out.write(req.toString().getBytes("UTF-8"));
      }
      StringBuilder body = new StringBuilder();
      try (BufferedReader in =
          new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"))) {
        String s;
        while ((s = in.readLine()) != null) body.append(s);
      }
      JSONArray points =
          new JSONObject(body.toString())
              .getJSONArray("routes")
              .getJSONObject(0)
              .getJSONObject("polyline")
              .getJSONObject("geoJsonLinestring")
              .getJSONArray("coordinates");
      if (points.length() < 2) throw new IOException();
      double[][] route = new double[points.length()][2];
      for (int i = 0; i < route.length; i++) {
        JSONArray xy = points.getJSONArray(i);
        route[i][0] = xy.getDouble(0);
        route[i][1] = xy.getDouble(1);
      }
      return route;
    } finally {
      conn.disconnect();
    }
  }

  void updateTarget() {
    RoutePointer p =
        RoutePointer.follow(
            line, segment, fix.getLongitude(), fix.getLatitude(), Math.max(10, fix.getSpeed() * 3));
    segment = p.index;
    if (p.error > Math.max(30, fix.getAccuracy() * 1.5)) {
      finishGuide("Off the HUD route. Check Maps and restart live guidance.");
      return;
    }
    if (p.remaining < 8 && p.error < 12) {
      finishGuide("Destination nearby. Check Maps.");
      return;
    }
    bearing = p.bearing;
    remaining = (int) Math.round(p.remaining);
    valid = true;
  }

  public void onSensorChanged(SensorEvent e) {
    float[] r = new float[9];
    SensorManager.getRotationMatrixFromVector(r, e.values);
    // Track the phone's top edge when flat and the back camera when upright.
    double x = r[1], y = r[4];
    if (Math.hypot(x, y) < .5) {
      x = -r[2];
      y = -r[5];
    }
    double a = Math.toDegrees(Math.atan2(x, y));
    north = Double.isNaN(north) ? a : north + 0.22 * Math.IEEEremainder(a - north, 360);
  }

  public void onAccuracyChanged(Sensor s, int accuracy) {}

  public void onStatusChanged(String p, int s, Bundle b) {}

  public void onProviderEnabled(String p) {}

  public void onProviderDisabled(String p) {
    finishGuide("GPS is off. Location updates stopped.");
  }

  void updateWeather(long now) {
    boolean fresh = fix != null && now >= lastFix && now - lastFix < 90000;
    gpsStatus =
        fresh
            ? "GPS weather  ·  Check the HUD clock for current conditions."
            : "Searching for GPS… Try outdoors with a clear view of the sky.";
    if (offline) gpsStatus += "\nCheck Wi-Fi and the Pi receiver version.";
    if (busy || (now < nextWeather && waitingForFix == !fresh)) return;
    waitingForFix = !fresh;
    nextWeather = now + 60000;
    JSONObject data =
        fresh
            ? Link.command(
                "weather_location",
                "lat",
                String.format(Locale.US, "%.2f", fix.getLatitude()),
                "lon",
                String.format(Locale.US, "%.2f", fix.getLongitude()))
            : Link.command("weather_wait");
    sendGps(data, fresh ? lastFix + 90000 : now + 10000);
  }

  void updateCoordinates(long now) {
    boolean fresh = fix != null && now >= lastFix && now - lastFix < FIX_LIFETIME_MS;
    String lat = "", lon = "", accuracy = "";
    if (fresh) {
      lat = String.format(Locale.US, "%.5f", fix.getLatitude());
      lon = String.format(Locale.US, "%.5f", fix.getLongitude());
      if (fix.hasAccuracy()) accuracy = Long.toString((long) Math.ceil(fix.getAccuracy()));
      gpsStatus =
          "Lat   "
              + lat
              + "°\nLon  "
              + lon
              + "°"
              + (accuracy.isEmpty() ? "" : "   ±" + accuracy + " m");
    } else {
      gpsStatus = "Searching for GPS… Try outdoors with a clear view of the sky.";
    }
    if (offline) gpsStatus += "\nCheck Wi-Fi and the Pi receiver version.";
    if (code.isEmpty() || busy || now - lastSend < 1000) return;
    lastSend = now;
    JSONObject data =
        !fresh
            ? Link.command("gps_wait")
            : accuracy.isEmpty()
                ? Link.command("gps", "lat", lat, "lon", lon)
                : Link.command("gps", "lat", lat, "lon", lon, "accuracy", accuracy);
    sendGps(data, fresh ? lastFix + FIX_LIFETIME_MS : now + 4000);
  }

  void sendGps(JSONObject data, long expires) {
    busy = true;
    int session = generation;
    Link.send(
        Link.prefs(this),
        code,
        data,
        (ok, msg) -> {
          if (session != generation || closed) return;
          busy = false;
          offline = !ok;
          if (!ok) nextWeather = SystemClock.elapsedRealtime() + 10000;
        },
        () ->
            !closed
                && generation == session
                && SystemClock.elapsedRealtime() < expires
                && code.equals(Link.code(this)));
  }

  final Runnable tick =
      new Runnable() {
        public void run() {
          if (closed) return;
          main.postDelayed(this, weather ? 1000 : 250);
          if (!code.equals(Link.code(Guidance.this))) {
            stopSelf();
            return;
          }
          long now = SystemClock.elapsedRealtime();
          if (gpsActive()) {
            if (weather) updateWeather(now);
            else updateCoordinates(now);
            return;
          }
          if (!valid || busy || now - lastFix > 7000) return;
          double heading = north + declination;
          if (Double.isNaN(heading)) {
            if (!fix.hasBearing() || fix.getSpeed() < 0.8) return;
            heading = fix.getBearing();
          }
          busy = true;
          Link.send(
              Link.prefs(Guidance.this),
              code,
              Link.command(
                  "bearing",
                  "angle",
                  Double.toString(Math.IEEEremainder(bearing - heading, 360)),
                  "meters",
                  Integer.toString(remaining)),
              (ok, msg) -> busy = false);
        }
      };

  void clearHud() {
    if (code != null && !code.isEmpty() && code.equals(Link.code(this)))
      Link.send(Link.prefs(this), code, Link.command(weather ? "weather_stop" : "clear_nav"), null);
  }

  public void onDestroy() {
    closed = true;
    clearHud();
    weather = false;
    running = false;
    coordinates = false;
    gpsStatus = "";
    fix = null;
    main.removeCallbacks(tick);
    if (gps != null) gps.removeUpdates(this);
    if (sensors != null) sensors.unregisterListener(this);
    worker.shutdownNow();
    stopForeground(STOP_FOREGROUND_REMOVE);
    super.onDestroy();
  }
}
