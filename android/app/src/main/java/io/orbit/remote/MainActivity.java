package io.orbit.remote;

import android.app.*;
import android.content.*;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.util.*;
import java.util.regex.*;

public final class MainActivity extends Activity {
  static final int BG = 0xff090d10,
      CARD = 0xff151d21,
      LINE = 0xff273339,
      MINT = 0xff7cf6bf,
      INK = 0xff09251e,
      WHITE = 0xfff2f7f6,
      DIM = 0xff9cabb2;
  static final int MATCH = -1, WRAP = -2;
  static final String[] TABS = {"Display", "Text", "Maps", "YouTube"};
  static final int[] ICONS = {
    R.drawable.display, R.drawable.message, R.drawable.map, R.drawable.video
  };
  static final String[] MODES = {"donut", "river", "reader", "clock"};
  static final String[] LABELS = {"Donut", "River", "Reader", "Clock"};
  static final int[] ART = {
    R.drawable.donut, R.drawable.river, R.drawable.reader, R.drawable.clock
  };
  LinearLayout root, body, nav;
  TextView pair;
  Scope scope;
  ScrollView scroll;
  int tab = 0, selected = 0, mode = 0;
  boolean playing = true;
  String notes = "", destination = "", video = "";
  WebView web;
  TextView share;
  View fullScreen;
  WebChromeClient.CustomViewCallback fullCallback;
  String pendingAccess;
  Switch permissionSwitch;
  String permissionKey;
  SharedPreferences prefs;

  int dp(int n) {
    return Math.round(n * getResources().getDisplayMetrics().density);
  }

  LinearLayout stack(boolean horizontal) {
    LinearLayout l = new LinearLayout(this);
    l.setOrientation(horizontal ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
    if (horizontal) l.setGravity(Gravity.CENTER_VERTICAL);
    return l;
  }

  void pad(View v, int x, int y) {
    v.setPadding(dp(x), dp(y), dp(x), dp(y));
  }

  LinearLayout.LayoutParams params(int w, int h) {
    return new LinearLayout.LayoutParams(w > 0 ? dp(w) : w, h > 0 ? dp(h) : h);
  }

  void add(LinearLayout p, View v, int h, int gap) {
    LinearLayout.LayoutParams lp = params(MATCH, h);
    lp.topMargin = dp(gap);
    p.addView(v, lp);
  }

  void put(View v, int h, int gap) {
    add(body, v, h, gap);
  }

  void flex(LinearLayout p, View v, int h, int gap) {
    LinearLayout.LayoutParams lp = params(0, h);
    lp.weight = 1;
    lp.leftMargin = dp(gap);
    p.addView(v, lp);
  }

  GradientDrawable box(int color, int radius, int border) {
    GradientDrawable d = new GradientDrawable();
    d.setColor(color);
    d.setCornerRadius(dp(radius));
    if (border != 0) d.setStroke(dp(1), border);
    return d;
  }

  TextView text(String s, int size, int color, boolean bold) {
    TextView t = new TextView(this);
    t.setText(s);
    t.setTextColor(color);
    t.setTextSize(size);
    t.setTypeface(Typeface.create(bold ? "sans-serif-medium" : "sans-serif", Typeface.NORMAL));
    t.setGravity(Gravity.CENTER_VERTICAL);
    t.setIncludeFontPadding(false);
    t.setLineSpacing(dp(2), 1f);
    return t;
  }

  Drawable icon(int id, int color, int size) {
    Drawable d = getDrawable(id).mutate();
    d.setTint(color);
    d.setBounds(0, 0, dp(size), dp(size));
    return d;
  }

  void buttonStyle(View v, int bg, int border, int radius) {
    v.setBackground(
        new RippleDrawable(ColorStateList.valueOf(0x337cf6bf), box(bg, radius, border), null));
    v.setFocusable(true);
  }

  TextView button(String s, int drawable, boolean primary, Runnable click) {
    int fg = primary ? INK : WHITE;
    TextView t = text(s, 15, fg, true);
    t.setGravity(Gravity.CENTER);
    pad(t, 8, 0);
    if (drawable != 0) t.setCompoundDrawables(icon(drawable, fg, 19), null, null, null);
    t.setCompoundDrawablePadding(dp(9));

    buttonStyle(t, primary ? MINT : CARD, primary ? 0 : LINE, 15);
    t.setOnClickListener(v -> click.run());
    return t;
  }

  TextView glyph(String label, int id, Runnable click) {
    TextView t = button("", id, false, click);
    pad(t, 16, 0);
    t.setContentDescription(label);
    return t;
  }

  void title(String s) {
    TextView t = text(s, 30, WHITE, true);
    t.setLetterSpacing(-.035f);
    put(t, WRAP, 8);
  }

  void info(String s) {
    put(text(s, 14, DIM, false), WRAP, 10);
  }

  void section(String s) {
    TextView t = text(s.toUpperCase(Locale.US), 11, MINT, true);
    t.setLetterSpacing(.13f);
    put(t, WRAP, 24);
  }

  EditText field(String hint, String value, int lines) {
    EditText e = new EditText(this);
    e.setBackground(box(0xff11191d, 15, LINE));
    e.setTextColor(WHITE);
    e.setHint(hint);
    e.setHintTextColor(0xff87969d);
    e.setText(value);
    e.setTextSize(16);
    pad(e, 16, 15);
    e.setGravity(Gravity.START | Gravity.TOP);
    e.setSingleLine(lines == 1);
    if (lines > 1) e.setLines(lines);
    return e;
  }

  void toast(String s) {
    Toast.makeText(this, s, Toast.LENGTH_LONG).show();
  }

  boolean paired() {
    return !Link.code(this).isEmpty();
  }

  void updatePair() {
    pair.setText(paired() ? "Paired" : "Pair HUD");
    pair.setTextColor(paired() ? MINT : WHITE);
    pair.setCompoundDrawables(icon(R.drawable.link, MINT, 17), null, null, null);
  }

  @Override
  public void onCreate(Bundle b) {
    super.onCreate(b);
    prefs = Link.prefs(this);
    diameter = prefs.getInt("diameter", 0);
    offsetX = prefs.getInt("x", 0);
    offsetY = prefs.getInt("y", 0);
    root = stack(false);
    root.setBackgroundColor(BG);
    if (Build.VERSION.SDK_INT >= 30) {
      getWindow().setDecorFitsSystemWindows(false);
      root.setOnApplyWindowInsetsListener(
          (v, in) -> {
            Insets pad =
                in.getInsets(
                    WindowInsets.Type.systemBars()
                        | WindowInsets.Type.displayCutout()
                        | WindowInsets.Type.ime());
            v.setPadding(pad.left, pad.top, pad.right, pad.bottom);
            return in;
          });
    }
    LinearLayout top = stack(true);
    pad(top, 20, 12);
    ImageView logo = new ImageView(this);
    logo.setImageResource(R.drawable.orbit);
    top.addView(logo, params(37, 37));
    TextView brand = text("Orbit", 24, WHITE, true);
    brand.setLetterSpacing(-.04f);
    flex(top, brand, 42, 8);
    pair = text("", 13, WHITE, true);
    pair.setGravity(Gravity.CENTER);
    pair.setCompoundDrawablePadding(dp(7));
    pad(pair, 14, 0);
    buttonStyle(pair, CARD, LINE, 22);
    pair.setOnClickListener(v -> pairDialog());
    top.addView(pair, params(WRAP, 40));
    updatePair();
    add(root, top, 68, 0);
    scroll = new ScrollView(this);
    scroll.setVerticalScrollBarEnabled(false);
    body = stack(false);
    body.setPadding(dp(22), dp(6), dp(22), dp(20));
    scroll.addView(body, new ScrollView.LayoutParams(MATCH, WRAP));
    root.addView(scroll, new LinearLayout.LayoutParams(MATCH, 0, 1));
    nav = stack(true);
    nav.setBackgroundColor(0xff0f1519);
    pad(nav, 6, 0);
    add(root, nav, 78, 0);
    setContentView(root);
    if (Intent.ACTION_SEND.equals(getIntent().getAction())) {
      String value = getIntent().getStringExtra(Intent.EXTRA_TEXT);
      if (value != null) {
        if (videoId(value) != null) {
          video = value;
          tab = 3;
        } else {
          notes = value;
          tab = 1;
        }
      }
    }
    show(tab);
  }

  void show(int index) {
    closeVideo();
    root.removeCallbacks(gpsMonitor);
    if (index != 2) clearGpsView();
    tab = index;
    share = null;
    scope = null;
    body.removeAllViews();
    nav.removeAllViews();
    scroll.scrollTo(0, 0);
    for (int i = 0; i < TABS.length; i++) {
      final int k = i;
      int color = i == tab ? MINT : DIM;
      TextView t = text(TABS[i], 12, color, true);
      t.setGravity(Gravity.CENTER);
      t.setCompoundDrawablePadding(dp(4));
      pad(t, 0, 8);
      t.setCompoundDrawables(null, icon(ICONS[i], color, 23), null, null);
      t.setOnClickListener(
          v -> {
            if (tab != k) show(k);
          });
      t.setFocusable(true);
      flex(nav, t, 62, 0);
    }
    if (tab == 0) display();
    else if (tab == 1) messages();
    else if (tab == 2) maps();
    else youtube();
  }

  void display() {
    LinearLayout head = stack(true);
    TextView t = text("Display", 30, WHITE, true);
    t.setLetterSpacing(-.03f);
    flex(head, t, 42, 0);
    TextView badge = text("LOCAL PREVIEW", 10, DIM, true);
    badge.setLetterSpacing(.12f);
    head.addView(badge);
    put(head, 42, 0);
    scope = new Scope(this, selected);
    playing = true;
    int height = getResources().getConfiguration().screenHeightDp;
    put(scope, Math.max(180, Math.min(244, height - 685)), 6);
    TextView label = text(Scope.NAMES[selected], 21, WHITE, true);
    label.setGravity(Gravity.CENTER);
    put(label, 30, 4);
    TextView hint =
        text(
            selected == 3 ? "Drag to move  ·  Sample weather" : "Drag to move  ·  Tap to pause",
            13,
            DIM,
            false);
    hint.setGravity(Gravity.CENTER);
    put(hint, 21, 0);
    scope.setOnClickListener(
        v -> {
          if (selected == 3) return;
          playing = !playing;
          scope.setPlaying(playing);
          hint.setText(playing ? "Drag to move  ·  Tap to pause" : "Drag to move  ·  Tap to play");
        });
    positionControls();
    LinearLayout tiles = stack(true);
    put(tiles, 78, 10);
    for (int i = 0; i < 4; i++) {
      final int k = i;
      boolean active = i == selected;
      int c = active ? MINT : DIM;
      TextView b = text(LABELS[i], 13, c, true);
      b.setGravity(Gravity.CENTER);
      b.setCompoundDrawables(null, icon(ART[i], c, 24), null, null);
      b.setCompoundDrawablePadding(dp(6));
      pad(b, 0, 12);
      buttonStyle(b, active ? 0xff132e28 : CARD, active ? 0xff51be96 : LINE, 16);
      b.setOnClickListener(
          v -> {
            selected = k;
            show(0);
          });
      flex(tiles, b, 78, i == 0 ? 0 : 8);
    }
    sizeControls();
    LinearLayout row = stack(true);
    put(row, 54, 18);
    flex(row, button("Play on HUD", 0, true, () -> send(MODES[selected])), 54, 0);
    for (int i = 0; i < 2; i++) {
      final int k = i;
      TextView b =
          glyph(
              i == 0 ? "Rotate HUD 90 degrees" : "Mirror HUD",
              i == 0 ? R.drawable.rotate : R.drawable.mirror,
              () -> send(k == 0 ? "rotate" : "mirror"));
      LinearLayout.LayoutParams lp = params(52, 54);
      lp.leftMargin = dp(9);
      row.addView(b, lp);
    }
    TextView blank = text("Blank HUD", 14, DIM, true);
    blank.setGravity(Gravity.CENTER);
    blank.setOnClickListener(v -> send("blank"));
    put(blank, 44, 4);
  }

  int offsetX, offsetY, limitX, limitY;
  TextView center;
  TextView[] arrows;

  void positionControls() {
    LinearLayout row = stack(true);
    put(row, 48, 8);
    arrows = new TextView[4];
    String[] symbols = {"←", "→", "↑", "↓"};
    String[] directions = {"left", "right", "up", "down"};
    int[] dx = {-1, 1, 0, 0}, dy = {0, 0, -1, 1};
    for (int i = 0; i < 4; i++) {
      if (i == 2) {
        center = button("", 0, false, () -> moveCircle(0, 0, true));
        center.setTextSize(13);
        pad(center, 0, 0);
        flex(row, center, 48, 6);
      }
      final int k = i;
      TextView arrow =
          button(
              symbols[i],
              0,
              false,
              () -> {
                int x = clamp(offsetX, limitX), y = clamp(offsetY, limitY);
                moveCircle(x + dx[k], y + dy[k], true);
              });
      arrow.setTextSize(22);
      arrow.setContentDescription("Move circle " + directions[i] + " one pixel");
      LinearLayout.LayoutParams lp = params(46, 48);
      lp.leftMargin = dp(i == 0 ? 0 : 6);
      row.addView(arrow, lp);
      arrows[i] = arrow;
    }
    scope.listener = this::moveCircle;
  }

  static int clamp(int offset, int limit) {
    return Math.max(-limit, Math.min(limit, offset));
  }

  void moveCircle(int x, int y, boolean commit) {
    x = clamp(x, limitX);
    y = clamp(y, limitY);
    scope.setCircle(240 - 2 * limitX, x, y);
    center.setText("Center\nX " + x + "   Y " + y);
    center.setContentDescription("Center circle. X " + x + " Y " + y + " pixels");
    for (int i = 0; i < 4; i++) {
      boolean enabled =
          i == 0 ? x > -limitX : i == 1 ? x < limitX : i == 2 ? y > -limitY : y < limitY;
      arrows[i].setEnabled(enabled);
      arrows[i].setAlpha(enabled ? 1f : 0.35f);
    }
    if (commit) {
      offsetX = x;
      offsetY = y;
      saveLayout();
    }
  }

  int diameter;
  TextView diameterReadout;
  SeekBar diameterSlider;
  TextView[] presets;
  static final int[] SIZES = {0, 75, 100, 110};

  void sizeControls() {
    LinearLayout header = stack(true);
    flex(header, text("Circle diameter", 15, WHITE, true), 25, 0);
    diameterReadout = text("", 14, MINT, true);
    header.addView(diameterReadout);
    put(header, 25, 18);
    diameterSlider = new SeekBar(this);
    diameterSlider.setMin(50);
    diameterSlider.setMax(110);
    diameterSlider.setContentDescription("Circle diameter in hundredths of an inch");
    diameterSlider.setProgressTintList(ColorStateList.valueOf(MINT));
    diameterSlider.setThumbTintList(ColorStateList.valueOf(MINT));
    diameterSlider.setProgressBackgroundTintList(ColorStateList.valueOf(LINE));
    put(diameterSlider, 44, 0);
    LinearLayout options = stack(true);
    put(options, 40, 0);
    String[] names = {"Auto", "0.75 in", "1.00 in", "Full"};
    presets = new TextView[SIZES.length];
    for (int i = 0; i < presets.length; i++) {
      final int value = SIZES[i];
      TextView choice = text(names[i], 13, WHITE, true);
      choice.setGravity(Gravity.CENTER);
      choice.setOnClickListener(
          v -> {
            previewSize(value);
            saveLayout();
          });
      presets[i] = choice;
      flex(options, choice, 40, i == 0 ? 0 : 8);
    }
    previewSize(diameter);
    diameterSlider.setOnSeekBarChangeListener(
        new SeekBar.OnSeekBarChangeListener() {
          boolean dragging;

          public void onStartTrackingTouch(SeekBar bar) {
            dragging = true;
          }

          public void onProgressChanged(SeekBar bar, int value, boolean fromUser) {
            if (!fromUser) return;
            previewSize(value);
            if (!dragging) saveLayout();
          }

          public void onStopTrackingTouch(SeekBar bar) {
            dragging = false;
            previewSize(bar.getProgress());
            saveLayout();
          }
        });
  }

  void previewSize(int value) {
    diameter = value;
    int effective = value == 0 ? (selected == 1 ? 75 : 110) : value;
    int pixels = effective == 110 ? 240 : 2 * (int) (effective * 25.4 / (200 * 0.11655));
    diameterReadout.setText(
        String.format(Locale.US, "%.2f in  ·  %d px", effective / 100.0, pixels));
    diameterSlider.setProgress(effective);
    limitX = (240 - pixels) / 2;
    limitY = (280 - pixels) / 2;
    moveCircle(offsetX, offsetY, false);
    for (int i = 0; i < presets.length; i++) {
      boolean active = value == SIZES[i];
      TextView choice = presets[i];
      choice.setSelected(active);
      choice.setTextColor(active ? MINT : DIM);
      buttonStyle(choice, active ? 0xff132e28 : CARD, active ? 0xff51be96 : LINE, 12);
    }
  }

  void saveLayout() {
    prefs.edit().putInt("diameter", diameter).putInt("x", offsetX).putInt("y", offsetY).apply();
    if (!paired()) return;
    String value =
        diameter == 0
            ? "auto"
            : diameter == 110 ? "full" : String.format(Locale.US, "%.2f", diameter / 100.0);
    Link.send(
        this,
        Link.command(
            "layout",
            "diameter",
            value,
            "x",
            Integer.toString(offsetX),
            "y",
            Integer.toString(offsetY)),
        (ok, msg) -> {
          if (!ok)
            toast(
                "Layout saved on phone only. Check Wi-Fi and update the Pi receiver, then retry.");
        });
  }

  void savedDisplay() {
    TextView status = text("", 15, DIM, false);
    pad(status, 24, 12);
    AlertDialog dialog =
        new AlertDialog.Builder(this)
            .setTitle("Paired HUD")
            .setView(status)
            .setPositiveButton("Done", null)
            .setNegativeButton("Retry", null)
            .setNeutralButton(
                "Forget",
                (d, w) -> {
                  stopShare();
                  prefs
                      .edit()
                      .clear()
                      .putInt("diameter", diameter)
                      .putInt("x", offsetX)
                      .putInt("y", offsetY)
                      .apply();
                  updatePair();
                  show(tab);
                })
            .show();
    Button retry = dialog.getButton(AlertDialog.BUTTON_NEGATIVE);
    retry.setOnClickListener(
        v -> {
          retry.setEnabled(false);
          status.setText("Looking for your saved HUD…");
          Link.send(
              this,
              Link.command("ping"),
              (ok, message) -> {
                if (!dialog.isShowing()) return;
                status.setText(
                    ok
                        ? "Connected. Orbit remembers this Pi and reconnects automatically on the"
                            + " same Wi-Fi."
                        : "Pairing saved. Make sure the Pi is running and both devices are on the"
                            + " same Wi-Fi. Orbit will retry when you send.");
                retry.setEnabled(true);
              });
        });
    retry.performClick();
  }

  void pairDialog() {
    if (ScreenShare.running) {
      toast("Stop screen sharing before opening private pairing details.");
      return;
    }
    if (paired()) {
      savedDisplay();
      return;
    }
    LinearLayout form = stack(false);
    pad(form, 24, 6);
    add(
        form,
        text(
            "Run orbit_pi.py on the Pi and join the same Wi-Fi. Paste the full private code from"
                + " its terminal.",
            15,
            DIM,
            false),
        WRAP,
        4);
    EditText code = field("Address, fingerprint and key", "", 3);
    code.setInputType(
        InputType.TYPE_CLASS_TEXT
            | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
    add(form, code, 112, 16);
    AlertDialog.Builder b =
        new AlertDialog.Builder(this)
            .setTitle("Pair your HUD")
            .setView(form)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Pair", null);
    AlertDialog dialog = b.create();
    dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    dialog.show();
    dialog
        .getButton(-1)
        .setOnClickListener(
            v -> {
              String value = code.getText().toString().trim();
              v.setEnabled(false);
              Link.send(
                  null,
                  value,
                  Link.command("ping"),
                  (ok, message) -> {
                    v.setEnabled(true);
                    if (!dialog.isShowing()) return;
                    if (!ok) {
                      code.setError(message);
                      return;
                    }
                    if (!value.equals(Link.code(this))) {
                      stopShare();
                      prefs
                          .edit()
                          .clear()
                          .putString("pair", value)
                          .putInt("diameter", diameter)
                          .putInt("x", offsetX)
                          .putInt("y", offsetY)
                          .apply();
                    }
                    updatePair();
                    dialog.dismiss();
                    toast("HUD saved. Orbit will reconnect automatically.");
                    saveLayout();
                    show(tab);
                  });
            });
  }

  void send(String action, String... values) {
    if (!paired()) {
      pairDialog();
      return;
    }
    if (Guidance.running
        && !(Guidance.weather && action.equals("clock"))
        && (action.equals("blank")
            || action.equals("text")
            || Arrays.asList(MODES).contains(action)))
      stopService(new Intent(this, Guidance.class));
    if (ScreenShare.running
        && (action.equals("blank")
            || action.equals("text")
            || Arrays.asList(MODES).contains(action))) stopShare();
    Link.send(this, Link.command(action, values), (ok, msg) -> toast(ok ? "Sent to HUD" : msg));
  }

  void watch(EditText field, java.util.function.Consumer<String> after) {
    field.addTextChangedListener(
        new TextWatcher() {
          public void beforeTextChanged(CharSequence s, int a, int b, int n) {}

          public void onTextChanged(CharSequence s, int a, int b, int n) {
            after.accept(s.toString());
          }

          public void afterTextChanged(Editable e) {}
        });
  }

  void messages() {
    title("Send text");
    info("Flash a short message or scroll your meeting notes.");
    EditText edit = field("Type or paste your text", notes, 4);
    put(edit, 137, 18);
    watch(edit, s -> notes = s);
    LinearLayout actions = stack(true);
    put(actions, 50, 12);
    flex(
        actions,
        button(
            "Show 8 sec",
            0,
            true,
            () -> {
              if (validNotes(240)) send("alert", "text", notes);
            }),
        50,
        0);
    flex(
        actions,
        button(
            "Scroll notes",
            0,
            false,
            () -> {
              if (validNotes(6000)) send("text", "text", notes);
            }),
        50,
        10);
    TextView sms = text("Open in SMS composer  ↗", 14, MINT, true);
    sms.setGravity(Gravity.CENTER);
    sms.setOnClickListener(
        v ->
            launch(
                new Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:")).putExtra("sms_body", notes)));
    put(sms, 44, 4);
    section("Teleprompter");
    LinearLayout controls = stack(true);
    put(controls, 46, 10);
    String[] commands = {"back", "toggle", "next"};
    String[] names = {"Back", "Play / pause", "Next"};
    for (int i = 0; i < 3; i++) {
      final int k = i;
      flex(
          controls,
          button(names[i], 0, false, () -> send("control", "control", commands[k])),
          46,
          i == 0 ? 0 : 6);
    }
    LinearLayout speed = stack(true);
    put(speed, 46, 8);
    flex(speed, button("Slower", 0, false, () -> send("control", "control", "slower")), 46, 0);
    flex(speed, button("Faster", 0, false, () -> send("control", "control", "faster")), 46, 8);
    section("Notifications");
    permission(
        "messages",
        "Forward messages",
        "Sends sender names and message previews from messaging apps to your Pi. This may include"
            + " private texts.");
  }

  boolean validNotes(int max) {
    if (notes.trim().isEmpty()) {
      toast("Enter text first.");
      return false;
    }
    if (notes.length() > max) {
      toast("Use up to " + max + " characters.");
      return false;
    }
    return true;
  }

  boolean hasAccess() {
    ComponentName component = new ComponentName(this, Alerts.class);
    return getSystemService(NotificationManager.class)
        .isNotificationListenerAccessGranted(component);
  }

  void permission(String key, String label, String explanation) {
    Switch toggle = new Switch(this);
    toggle.setText(label);
    toggle.setTextSize(16);
    toggle.setTextColor(WHITE);
    toggle.setChecked(prefs.getBoolean(key, false));
    put(toggle, 52, 4);
    permissionSwitch = toggle;
    permissionKey = key;
    toggle.setChecked(hasAccess() && prefs.getBoolean(key, false));
    toggle.setOnClickListener(
        v -> {
          if (!toggle.isChecked()) {
            prefs.edit().putBoolean(key, false).apply();
            if (key.equals("nav") && paired()) send("clear_nav");
            return;
          }
          toggle.setChecked(false);
          if (!paired()) {
            pairDialog();
            return;
          }
          new AlertDialog.Builder(this)
              .setTitle(label + "?")
              .setMessage(
                  explanation
                      + " Android notification access can read all notifications. Orbit filters on"
                      + " this phone. You can turn forwarding off here.")
              .setNegativeButton("Cancel", null)
              .setPositiveButton(
                  hasAccess() ? "Enable" : "Allow access",
                  (d, w) -> {
                    if (hasAccess()) {
                      prefs.edit().putBoolean(key, true).apply();
                      toggle.setChecked(true);
                    } else {
                      pendingAccess = key;
                      launch(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));
                    }
                  })
              .show();
        });
    info(explanation);
    TextView access = text("Notification access settings  ↗", 14, MINT, true);
    access.setOnClickListener(
        v -> launch(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)));
    put(access, 45, 6);
  }

  TextView gpsButton, gpsReadout, weatherButton;
  final Runnable gpsMonitor =
      new Runnable() {
        public void run() {
          if (tab != 2 || gpsButton == null) return;
          boolean active = Guidance.gpsActive();
          String weatherLabel = Guidance.weather ? "Stop GPS weather" : "Use GPS for weather";
          if (!weatherLabel.contentEquals(weatherButton.getText()))
            weatherButton.setText(weatherLabel);
          String label =
              Guidance.coordinates
                  ? "Stop GPS"
                  : paired() ? "Show GPS on HUD" : "Show GPS on phone";
          String message =
              active
                  ? Guidance.gpsStatus
                  : paired()
                      ? "Show latitude, longitude and accuracy here and on your paired HUD until"
                          + " you stop."
                      : "See your coordinates here. Pair a HUD to show them on the LCD.";
          if (!label.contentEquals(gpsButton.getText())) gpsButton.setText(label);
          if (!message.contentEquals(gpsReadout.getText())) gpsReadout.setText(message);
          gpsReadout.setTextColor(active ? MINT : DIM);
          root.postDelayed(this, 500);
        }
      };

  void clearGpsView() {
    if (gpsReadout != null) gpsReadout.setText("");
    if (Guidance.coordinates && !paired()) stopService(new Intent(this, Guidance.class));
  }

  void toggleGps(boolean weather) {
    if (weather && !paired()) {
      pairDialog();
      return;
    }
    if (weather ? Guidance.weather : Guidance.coordinates) {
      stopService(new Intent(this, Guidance.class));
      return;
    }
    if ((Guidance.running && !Guidance.gpsActive()) || ScreenShare.running) {
      toast("Stop live directions or screen sharing first.");
      return;
    }
    if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)
        != android.content.pm.PackageManager.PERMISSION_GRANTED) {
      requestPermissions(
          new String[] {
            android.Manifest.permission.ACCESS_COARSE_LOCATION,
            android.Manifest.permission.ACCESS_FINE_LOCATION
          },
          weather ? 86 : 85);
      return;
    }
    startForegroundService(
        new Intent(this, Guidance.class).setAction(weather ? "weather" : "coordinates"));
  }

  void maps() {
    title("Maps & GPS");
    gpsReadout = text("", 16, DIM, false);
    gpsReadout.setBackground(box(CARD, 15, LINE));
    pad(gpsReadout, 16, 14);
    put(gpsReadout, WRAP, 12);
    gpsButton = button("", R.drawable.map, true, () -> toggleGps(false));
    put(gpsButton, 52, 10);
    weatherButton = button("", 0, false, () -> toggleGps(true));
    put(weatherButton, 52, 10);
    info(
        "GPS weather switches the HUD to the clock. Your Pi sends your location rounded to two"
            + " decimals to Open-Meteo until you stop.");
    gpsMonitor.run();
    section("Destination");
    EditText field = field("Address or place name", destination, 1);
    put(field, 56, 10);
    watch(field, s -> destination = s);
    LinearLayout modes = stack(true);
    put(modes, 49, 12);
    String[] labels = {"Drive", "Walk", "Bike"};
    for (int i = 0; i < 3; i++) {
      final int k = i;
      flex(
          modes,
          button(
              labels[k],
              0,
              i == mode,
              () -> {
                mode = k;
                show(2);
              }),
          49,
          i == 0 ? 0 : 8);
    }
    put(button("Start in Google Maps  ↗", 0, true, this::openMaps), 55, 16);
    section("On the HUD");
    put(button("Live 3D route arrow", 0, false, this::routeDialog), 52, 12);
    info(
        "Uses GPS and compass with a Google Routes API key. Hold the phone pointing forward. Stop"
            + " from the notification or below.");
    put(
        button(
            "Stop directions",
            0,
            false,
            () -> {
              if (Guidance.gpsActive()) {
                toast("Stop GPS or GPS weather first.");
                return;
              }
              stopService(new Intent(this, Guidance.class));
              send("clear_nav");
            }),
        49,
        12);
    permission(
        "nav",
        "Maps turn arrows",
        "Shows upcoming turns from English Google Maps notifications without an API key."
            + " Unrecognized cues appear as text.");
  }

  String routeMode() {
    return new String[] {"DRIVE", "WALK", "BICYCLE"}[mode];
  }

  void openMaps() {
    if (destination.trim().isEmpty()) {
      toast("Enter a destination.");
      return;
    }
    Uri url =
        Uri.parse("https://www.google.com/maps/dir/")
            .buildUpon()
            .appendQueryParameter("api", "1")
            .appendQueryParameter("destination", destination.trim())
            .appendQueryParameter(
                "travelmode", new String[] {"driving", "walking", "bicycling"}[mode])
            .appendQueryParameter("dir_action", "navigate")
            .build();
    openPreferred(url, "com.google.android.apps.maps");
  }

  void routeDialog() {
    if (!paired()) {
      pairDialog();
      return;
    }
    if (destination.trim().isEmpty()) {
      toast("Enter a destination.");
      return;
    }
    if (ScreenShare.running) {
      toast("Stop sharing before starting live directions.");
      return;
    }
    if (Guidance.running) {
      toast(Guidance.gpsActive() ? "Stop GPS first." : "Stop your current route first.");
      return;
    }
    if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)
        != android.content.pm.PackageManager.PERMISSION_GRANTED) {
      requestPermissions(
          new String[] {
            android.Manifest.permission.ACCESS_COARSE_LOCATION,
            android.Manifest.permission.ACCESS_FINE_LOCATION
          },
          84);
      return;
    }
    LinearLayout form = stack(false);
    pad(form, 22, 8);
    add(
        form,
        text(
            "Uses precise GPS and the compass until you stop. Sends your start and destination to"
                + " Google Routes for a separate route that may differ from Maps. Requires a Routes"
                + " API key and may incur charges. Walking and cycling routes may lack safe paths."
                + " Check Maps and your surroundings.",
            14,
            DIM,
            false),
        WRAP,
        0);
    EditText key = field("Google Routes API key", "", 1);
    key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
    key.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
    add(form, key, 56, 12);
    AlertDialog dialog =
        new AlertDialog.Builder(this)
            .setTitle("Live route arrow")
            .setView(form)
            .setNegativeButton("Cancel", null)
            .setPositiveButton(
                "Start",
                (d, w) -> {
                  String value = key.getText().toString().trim();
                  if (value.isEmpty()) {
                    toast("A Routes API key is required for live guidance.");
                    return;
                  }
                  startForegroundService(
                      new Intent(this, Guidance.class)
                          .putExtra("key", value)
                          .putExtra("destination", destination.trim())
                          .putExtra("mode", routeMode()));
                  openMaps();
                })
            .create();
    dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    dialog.show();
  }

  @Override
  public void onRequestPermissionsResult(int request, String[] permissions, int[] grants) {
    super.onRequestPermissionsResult(request, permissions, grants);
    if ((request == 85 || request == 86) && tab == 2) {
      if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)
          == android.content.pm.PackageManager.PERMISSION_GRANTED) toggleGps(request == 86);
      else toast("Allow precise location to use GPS.");
    }
    if (request == 84) {
      if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)
          == android.content.pm.PackageManager.PERMISSION_GRANTED) routeDialog();
      else toast("Live guidance needs precise location. Maps turn cues still work.");
    }
  }

  static String videoId(String input) {
    Matcher m =
        Pattern.compile(
                "(?:https?://)?(?:www\\.|m\\.|music\\.)?(?:youtu\\.be/|youtube\\.com/(?:watch\\?[^\\s]*?v=|shorts/|live/|embed/))([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
            .matcher(input);
    if (m.find()) return m.group(1);
    return input.matches("[A-Za-z0-9_-]{11}") ? input : null;
  }

  void youtube() {
    title("YouTube");
    info("Paste a video link to watch here, or search in YouTube.");
    EditText input = field("Video link or search", video, 1);
    put(input, 56, 18);
    watch(input, s -> video = s);
    FrameLayout player = new FrameLayout(this);
    Runnable loadVideo =
        () -> {
          String id = videoId(video.trim());
          if (id == null) {
            openYoutube();
            return;
          }
          if (web != null) {
            player.removeAllViews();
            web.destroy();
          }
          web = new WebView(this);
          web.getSettings().setJavaScriptEnabled(true);
          web.getSettings().setDomStorageEnabled(true);
          web.getSettings().setAllowFileAccess(false);
          web.getSettings().setAllowContentAccess(false);
          web.setBackgroundColor(Color.BLACK);
          web.setWebChromeClient(
              new WebChromeClient() {
                @Override
                public void onShowCustomView(View view, CustomViewCallback callback) {
                  if (fullScreen != null) {
                    callback.onCustomViewHidden();
                    return;
                  }
                  fullScreen = view;
                  fullCallback = callback;
                  view.setBackgroundColor(Color.BLACK);
                  addContentView(view, new FrameLayout.LayoutParams(MATCH, MATCH));
                  root.setVisibility(View.INVISIBLE);
                }

                @Override
                public void onHideCustomView() {
                  exitFullScreen();
                }
              });
          player.addView(web, new FrameLayout.LayoutParams(MATCH, dp(230)));
          String html =
              "<meta name='viewport' content='width=device-width,initial-scale=1'><body"
                  + " style='margin:0;background:black'><iframe width='100%' height='100%'"
                  + " style='border:0' src='https://www.youtube.com/embed/"
                  + id
                  + "?playsinline=1' allow='encrypted-media; fullscreen'"
                  + " allowfullscreen></iframe>";
          web.loadDataWithBaseURL(
              "https://" + getPackageName() + "/", html, "text/html", "UTF-8", null);
        };
    LinearLayout buttons = stack(true);
    flex(buttons, button("Watch on phone", 0, false, loadVideo), 54, 0);
    flex(
        buttons,
        button(
            "Watch on HUD",
            0,
            true,
            () -> {
              if (videoId(video.trim()) == null) {
                toast("Paste a YouTube video link first.");
                return;
              }
              if (!paired()) {
                pairDialog();
                return;
              }
              if (ScreenShare.running) {
                stopShare();
                return;
              }
              loadVideo.run();
              player.post(
                  () ->
                      player.requestRectangleOnScreen(
                          new Rect(0, 0, player.getWidth(), player.getHeight()), true));
              requestShare(true);
            }),
        54,
        8);
    put(buttons, 54, 12);
    put(player, WRAP, 12);
    put(button("Open YouTube  ↗", 0, false, this::openYoutube), 49, 4);
    section("Mirror to HUD");
    info(
        "Watch on HUD sends the visible Orbit player. Share screen sends the selected app or"
            + " display. Protected video can appear black. Audio stays on your phone.");
    share =
        button(
            "Share screen",
            0,
            true,
            () -> {
              if (ScreenShare.running) stopShare();
              else requestShare(false);
            });
    put(share, 54, 12);
    shareStatus = text("", 14, MINT, false);
    put(shareStatus, WRAP, 8);
    root.removeCallbacks(shareMonitor);
    root.post(shareMonitor);
  }

  TextView shareStatus;
  boolean requestPlayer;

  void requestShare(boolean player) {
    if (!paired()) {
      pairDialog();
      return;
    }
    if (ScreenShare.running) {
      toast("Stop the current share first.");
      return;
    }
    if (Guidance.gpsActive()) {
      toast("Stop GPS in Maps before sharing.");
      return;
    }
    if (player && web == null) {
      toast("Load a YouTube video first.");
      return;
    }
    requestPlayer = player;
    new AlertDialog.Builder(this)
        .setTitle(player ? "Show the player on your HUD?" : "Share with your Pi?")
        .setMessage(
            player
                ? "Allow screen capture, keep the Orbit player visible and press Play. Android"
                    + " captures the display. Orbit sends the player area, including anything"
                    + " covering it. Use only while stationary."
                : "The selected app or entire display will be visible on the HUD. Stop from"
                    + " Android’s sharing indicator or return here. Use only while stationary.")
        .setNegativeButton("Cancel", null)
        .setPositiveButton(
            "Continue",
            (d, w) -> {
              MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
              Intent capture =
                  player && Build.VERSION.SDK_INT >= 34
                      ? manager.createScreenCaptureIntent(
                          android.media.projection.MediaProjectionConfig
                              .createConfigForDefaultDisplay())
                      : manager.createScreenCaptureIntent();
              startActivityForResult(capture, 72);
            })
        .show();
  }

  final Runnable shareMonitor =
      new Runnable() {
        public void run() {
          if (isDestroyed() || tab != 3) return;
          refreshShare();
          if (ScreenShare.playerOnly) updateCrop();
          root.postDelayed(this, 150);
        }
      };

  void updateCrop() {
    View target = fullScreen != null ? fullScreen : web;
    Rect rect = new Rect();
    if (target == null || !hasWindowFocus() || !target.getGlobalVisibleRect(rect)) {
      ScreenShare.playerBounds = null;
      return;
    }
    int[] pos = new int[2];
    target.getLocationOnScreen(pos);
    android.util.DisplayMetrics m = new android.util.DisplayMetrics();
    getWindowManager().getDefaultDisplay().getRealMetrics(m);
    if (rect.height() < target.getHeight() - 3 || rect.width() < target.getWidth() - 3) {
      ScreenShare.playerBounds = null;
      return;
    }
    ScreenShare.playerBounds =
        new RectF(
            (float) pos[0] / m.widthPixels,
            (float) pos[1] / m.heightPixels,
            (float) (pos[0] + target.getWidth()) / m.widthPixels,
            (float) (pos[1] + target.getHeight()) / m.heightPixels);
    if (ScreenShare.active != null) ScreenShare.active.refreshPlayer(getWindow(), target);
  }

  void exitFullScreen() {
    if (fullScreen == null) return;
    ((ViewGroup) fullScreen.getParent()).removeView(fullScreen);
    fullScreen = null;
    root.setVisibility(View.VISIBLE);
    fullCallback.onCustomViewHidden();
    fullCallback = null;
  }

  @Override
  public void onBackPressed() {
    if (fullScreen != null) exitFullScreen();
    else super.onBackPressed();
  }

  void closeVideo() {
    root.removeCallbacks(shareMonitor);
    shareStatus = null;
    if (ScreenShare.playerOnly) stopShare();
    exitFullScreen();
    if (web != null) {
      web.stopLoading();
      if (web.getParent() != null) ((ViewGroup) web.getParent()).removeView(web);
      web.destroy();
      web = null;
    }
  }

  void openYoutube() {
    String id = videoId(video.trim());
    String url = "https://www.youtube.com/";
    if (id != null) url += "watch?v=" + id;
    else if (!video.trim().isEmpty()) url += "results?search_query=" + Uri.encode(video.trim());
    openPreferred(Uri.parse(url), "com.google.android.youtube");
  }

  void openPreferred(Uri uri, String pkg) {
    Intent intent = new Intent(Intent.ACTION_VIEW, uri).setPackage(pkg);
    if (intent.resolveActivity(getPackageManager()) == null) intent.setPackage(null);
    launch(intent);
  }

  void launch(Intent intent) {
    try {
      startActivity(intent);
    } catch (ActivityNotFoundException e) {
      toast("No compatible app is installed.");
    }
  }

  void refreshShare() {
    String label = ScreenShare.running ? "Stop sharing" : "Share screen";
    if (share != null && !share.getText().equals(label)) share.setText(label);
    if (shareStatus != null)
      shareStatus.setText(
          ScreenShare.running && ScreenShare.playerOnly && ScreenShare.playerBounds == null
              ? "Keep the full player visible to stream."
              : ScreenShare.status);
  }

  void stopShare() {
    stopService(new Intent(this, ScreenShare.class));
    root.postDelayed(this::refreshShare, 400);
  }

  @Override
  protected void onActivityResult(int req, int res, Intent data) {
    super.onActivityResult(req, res, data);
    if (req == 72 && res == RESULT_OK && data != null) {
      if (requestPlayer) updateCrop();
      startForegroundService(
          new Intent(this, ScreenShare.class)
              .putExtra("grant", data)
              .putExtra("player", requestPlayer));
      root.postDelayed(this::refreshShare, 800);
    }
  }

  @Override
  protected void onResume() {
    super.onResume();
    if (tab == 2) {
      root.removeCallbacks(gpsMonitor);
      gpsMonitor.run();
    }
    if (tab == 3) {
      root.removeCallbacks(shareMonitor);
      root.post(shareMonitor);
    }
    // Resolve any change of address before the next button press.
    if (paired() && !ScreenShare.running) Link.send(this, Link.command("ping"), null);
    refreshShare();
    if (pendingAccess != null) {
      if (hasAccess()) prefs.edit().putBoolean(pendingAccess, true).apply();
      else toast("Notification access is off. Forwarding stays disabled.");
      pendingAccess = null;
    }
    if (!hasAccess()) prefs.edit().remove("messages").remove("nav").apply();
    if (permissionSwitch != null)
      permissionSwitch.setChecked(hasAccess() && prefs.getBoolean(permissionKey, false));
    if (web != null) web.onResume();
    if (scope != null) scope.setPlaying(playing);
  }

  @Override
  protected void onPause() {
    root.removeCallbacks(shareMonitor);
    root.removeCallbacks(gpsMonitor);
    ScreenShare.playerBounds = null;
    if (scope != null) scope.setPlaying(false);
    if (web != null) web.onPause();
    super.onPause();
  }

  @Override
  protected void onStop() {
    clearGpsView();
    super.onStop();
  }

  @Override
  protected void onDestroy() {
    closeVideo();
    super.onDestroy();
  }
}
