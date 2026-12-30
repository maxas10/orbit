package io.orbit.remote;

import android.content.Context;
import android.graphics.*;
import android.graphics.drawable.*;
import android.view.*;
import java.util.*;

final class Scope extends View {
  static final String[] FILES = {"donut.gif", "river.gif", "reader.gif", "preview.png"};
  static final String[] NAMES = {"Spinning donut", "Sunstone Run", "Teleprompter", "Weather clock"};
  private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
  private final Path clip = new Path();
  private Drawable image;
  private boolean playing = true;
  private int index;

  interface MoveListener {
    void move(int x, int y, boolean commit);
  }

  private int diameter = 240, offsetX, offsetY;
  private float downX, downY;
  private int startX, startY;
  private boolean dragging;
  MoveListener listener;

  void setCircle(int pixels, int x, int y) {
    diameter = pixels;
    offsetX = x;
    offsetY = y;
    invalidate();
  }

  private float panelScale() {
    return Math.min(getWidth() / 262f, getHeight() / 302f);
  }

  @Override
  public boolean onTouchEvent(MotionEvent event) {
    float scale = panelScale();
    float x = event.getX(), y = event.getY();
    switch (event.getActionMasked()) {
      case MotionEvent.ACTION_DOWN:
        if (Math.abs(x - getWidth() / 2f) > 120 * scale
            || Math.abs(y - getHeight() / 2f) > 140 * scale) return false;
        getParent().requestDisallowInterceptTouchEvent(true);
        downX = x;
        downY = y;
        startX = offsetX;
        startY = offsetY;
        dragging = false;
        return true;
      case MotionEvent.ACTION_MOVE:
      case MotionEvent.ACTION_UP:
        boolean release = event.getActionMasked() == MotionEvent.ACTION_UP;
        if (!dragging
            && Math.hypot(x - downX, y - downY)
                > ViewConfiguration.get(getContext()).getScaledTouchSlop()) dragging = true;
        if (dragging)
          listener.move(
              startX + Math.round((x - downX) / scale),
              startY + Math.round((y - downY) / scale),
              release);
        else if (release) performClick();
        if (release) getParent().requestDisallowInterceptTouchEvent(false);
        return true;
      case MotionEvent.ACTION_CANCEL:
        getParent().requestDisallowInterceptTouchEvent(false);
        if (dragging) listener.move(startX, startY, false);
        return true;
      default:
        return true;
    }
  }

  @Override
  public boolean performClick() {
    return super.performClick();
  }

  Scope(Context c, int initial) {
    super(c);
    select(initial);
  }

  void select(int i) {
    if (image instanceof Animatable) ((Animatable) image).stop();
    if (image != null) image.setCallback(null);
    index = i;
    try {
      image =
          ImageDecoder.decodeDrawable(
              ImageDecoder.createSource(getContext().getAssets(), FILES[i]));
      image.setCallback(this);
      if (image instanceof AnimatedImageDrawable)
        ((AnimatedImageDrawable) image).setRepeatCount(-1);
    } catch (Exception e) {
      throw new IllegalStateException(e);
    }
    setContentDescription(NAMES[index] + " local preview");
    setPlaying(true);
  }

  void setPlaying(boolean active) {
    playing = active;
    if (image instanceof Animatable) {
      if (active) ((Animatable) image).start();
      else ((Animatable) image).stop();
    }
    invalidate();
  }

  @Override
  protected boolean verifyDrawable(Drawable d) {
    return d == image || super.verifyDrawable(d);
  }

  @Override
  protected void onDetachedFromWindow() {
    setPlaying(false);
    super.onDetachedFromWindow();
  }

  @Override
  protected void onDraw(Canvas c) {
    c.translate(getWidth() / 2f, getHeight() / 2f);
    c.scale(panelScale(), panelScale());
    p.setStyle(Paint.Style.FILL);
    p.setColor(Color.BLACK);
    c.drawRoundRect(-121, -141, 121, 141, 10, 10, p);
    p.setStyle(Paint.Style.STROKE);
    p.setStrokeWidth(1);
    p.setColor(0xff36534e);
    c.drawRoundRect(-121, -141, 121, 141, 10, 10, p);
    p.setColor(0xff77fbc1);
    p.setStrokeWidth(2);
    for (int sign : new int[] {-1, 1}) {
      c.drawLine(-130 * sign, 0, -124 * sign, 0, p);
      c.drawLine(0, -150 * sign, 0, -144 * sign, p);
    }
    c.save();
    c.translate(offsetX, offsetY);
    p.setStrokeWidth(1);
    p.setColor(0xff4b8e77);
    c.drawCircle(0, 0, diameter / 2f, p);
    float scale = diameter / 240f;
    c.scale(scale, scale);
    clip.reset();
    clip.addCircle(0, 0, 120, Path.Direction.CW);
    c.clipPath(clip);
    if (index == 1) c.scale(240f / 162, 240f / 162);
    if (index == 1 || index == 3) c.scale(-1, 1);
    image.setBounds(-120, -140, 120, 140);
    image.draw(c);
    c.restore();
  }
}
