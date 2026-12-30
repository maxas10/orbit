package io.orbit.remote;

// Track a local portion of the route so crossing streets don't jump ahead.
final class RoutePointer {
  int index;
  double error = Double.POSITIVE_INFINITY, bearing, remaining;

  static RoutePointer follow(
      double[][] route, int previous, double lon, double lat, double lookahead) {
    double sy = 111195, sx = sy * Math.cos(Math.toRadians(lat));
    RoutePointer p = new RoutePointer();
    double left = 0;
    for (int i = Math.max(0, previous - 2); i < Math.min(route.length - 1, previous + 80); i++) {
      double x = (route[i][0] - lon) * sx, y = (route[i][1] - lat) * sy;
      double dx = (route[i + 1][0] - route[i][0]) * sx, dy = (route[i + 1][1] - route[i][1]) * sy;
      double len = Math.hypot(dx, dy);
      double t = len == 0 ? 0 : Math.min(1, Math.max(0, -(x * dx + y * dy) / (len * len)));
      double dist = Math.hypot(x + dx * t, y + dy * t);
      if (dist < p.error) {
        p.index = i;
        p.error = dist;
        left = (1 - t) * len;
      }
    }
    double targetX = 0, targetY = 0;
    for (int i = p.index; i < route.length - 1; i++) {
      double dx = (route[i + 1][0] - route[i][0]) * sx, dy = (route[i + 1][1] - route[i][1]) * sy;
      double length = Math.hypot(dx, dy);
      double span = i == p.index ? left : length;
      if (p.remaining < lookahead) {
        double ratio = length == 0 ? 0 : Math.max(0, (p.remaining + span - lookahead) / length);
        targetX = (route[i + 1][0] - lon) * sx - dx * ratio;
        targetY = (route[i + 1][1] - lat) * sy - dy * ratio;
      }
      p.remaining += span;
    }
    p.bearing = Math.toDegrees(Math.atan2(targetX, targetY));
    return p;
  }
}
