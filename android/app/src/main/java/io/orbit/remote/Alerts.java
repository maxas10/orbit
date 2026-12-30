package io.orbit.remote;

import android.app.Notification;
import android.content.SharedPreferences;
import android.os.SystemClock;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import android.text.TextUtils;

public final class Alerts extends NotificationListenerService {
  private String last = "", navKey = "";
  private long previous;

  @Override
  public void onNotificationPosted(StatusBarNotification event) {
    SharedPreferences prefs = Link.prefs(this);
    String code = Link.code(this);
    if (event == null || code.isEmpty()) return;
    Notification n = event.getNotification();
    if (n.visibility == Notification.VISIBILITY_SECRET
        || (n.flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;
    boolean maps = "com.google.android.apps.maps".equals(event.getPackageName());
    if (maps) {
      if (Guidance.running
          || !prefs.getBoolean("nav", false)
          || !(Notification.CATEGORY_NAVIGATION.equals(n.category) || event.isOngoing())) return;
      navKey = event.getKey();
    } else if (!prefs.getBoolean("messages", false)
        || !Notification.CATEGORY_MESSAGE.equals(n.category)) return;
    CharSequence title = n.extras.getCharSequence(Notification.EXTRA_TITLE);
    CharSequence body = n.extras.getCharSequence(Notification.EXTRA_TEXT);
    if (TextUtils.isEmpty(body)) body = n.extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
    String text =
        ((title == null ? "" : title.toString()) + " " + (body == null ? "" : body.toString()))
            .trim();
    long now = SystemClock.elapsedRealtime();
    if (text.isEmpty() || (last.equals(text) && now - previous < 30000)) return;
    last = text;
    previous = now;
    Link.send(
        prefs,
        code,
        Link.command(
            maps ? "nav" : "alert", "text", text.substring(0, Math.min(240, text.length()))),
        null);
  }

  @Override
  public void onNotificationRemoved(StatusBarNotification event) {
    if (!Guidance.running
        && event != null
        && event.getKey().equals(navKey)
        && !Link.code(this).isEmpty()) {
      navKey = "";
      Link.send(this, Link.command("clear_nav"), null);
    }
  }
}
