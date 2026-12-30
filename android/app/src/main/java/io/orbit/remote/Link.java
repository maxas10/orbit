package io.orbit.remote;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.*;
import java.util.concurrent.*;
import javax.net.ssl.*;
import org.json.JSONObject;

final class Link {
  static final ExecutorService io = Executors.newSingleThreadExecutor();
  static final Handler ui = new Handler(Looper.getMainLooper());

  static SharedPreferences prefs(Context c) {
    return c.getSharedPreferences("orbit", 0);
  }

  static String code(Context c) {
    return prefs(c).getString("pair", "");
  }

  static JSONObject command(String action, String... fields) {
    JSONObject d = new JSONObject();
    try {
      d.put("action", action);
      for (int i = 0; i < fields.length; i += 2) d.put(fields[i], fields[i + 1]);
    } catch (Exception e) {
      throw new IllegalArgumentException(e);
    }
    return d;
  }

  interface Result {
    void done(boolean ok, String message);
  }

  static void send(Context context, JSONObject data, Result result) {
    send(prefs(context), code(context), data, result);
  }

  static void send(SharedPreferences prefs, String code, JSONObject data, Result result) {
    send(prefs, code, data, result, () -> true);
  }

  static void send(
      SharedPreferences prefs,
      String code,
      JSONObject data,
      Result result,
      java.util.function.BooleanSupplier stillCurrent) {
    io.execute(
        () -> {
          try (Session session = Session.open(prefs, code)) {
            // Reconnection may have outlived a GPS reading or the sharing session.
            if (!stillCurrent.getAsBoolean()) throw new IOException();
            String reply = session.post(data);
            if (result != null) ui.post(() -> result.done(true, reply));
          } catch (Exception e) {
            String message =
                e instanceof IllegalArgumentException
                    ? "Check the entire pairing code."
                    : "Could not reach the paired Pi. Check Wi-Fi and the receiver.";
            if (result != null) ui.post(() -> result.done(false, message));
          }
        });
  }

  static final class Session implements Closeable {
    final SSLSocket socket;
    final String token;
    final DataOutputStream out;
    final BufferedReader in;

    // Only retry a connection. Replaying a command could rotate the display twice.
    static Session open(SharedPreferences prefs, String code) throws Exception {
      if (prefs == null) return new Session(code); // First pairing uses the supplied address.
      if (code.isEmpty() || !code.equals(prefs.getString("pair", ""))) throw new IOException();
      String[] parts = code.trim().split("\\s+");
      String[] address = parts[0].split(":");
      String last = prefs.getString("lastHost", address[0]);
      String host = last;
      Session session;
      try {
        session = new Session(code, last);
      } catch (IOException unavailable) {
        host = Discovery.find(address[0], Integer.parseInt(address[1]), parts[2]);
        session = new Session(code, host);
      }
      if (!code.equals(prefs.getString("pair", ""))) {
        session.close();
        throw new IOException();
      }
      // The TLS handshake verified the original certificate before caching the address.
      if (!host.equals(last)) prefs.edit().putString("lastHost", host).apply();
      return session;
    }

    Session(String code) throws Exception {
      this(code, null);
    }

    private Session(String code, String host) throws Exception {
      String[] parts = code.trim().split("\\s+");
      if (parts.length != 3
          || !parts[0].matches("[0-9.]+:[0-9]{1,5}")
          || !parts[1].matches("[0-9a-f]{64}")
          || !parts[2].matches("[0-9a-f]{32}")) throw new IllegalArgumentException();
      String[] target = parts[0].split(":");
      token = parts[2];
      SSLContext tls = SSLContext.getInstance("TLS");
      tls.init(
          null,
          new TrustManager[] {
            new X509TrustManager() {
              public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
              }

              public void checkClientTrusted(X509Certificate[] chain, String type)
                  throws CertificateException {
                throw new CertificateException();
              }

              public void checkServerTrusted(X509Certificate[] chain, String type)
                  throws CertificateException {
                if (chain == null || chain.length == 0) throw new CertificateException();
                chain[0].checkValidity();
                try {
                  byte[] digest =
                      MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                  StringBuilder hex = new StringBuilder();
                  for (byte b : digest)
                    hex.append(Integer.toHexString(256 + (b & 255)).substring(1));
                  if (!hex.toString().equals(parts[1]))
                    throw new CertificateException("Unexpected Pi");
                } catch (NoSuchAlgorithmException e) {
                  throw new CertificateException(e);
                }
              }
            }
          },
          null);
      socket = (SSLSocket) tls.getSocketFactory().createSocket();
      try {
        socket.connect(
            new InetSocketAddress(host == null ? target[0] : host, Integer.parseInt(target[1])),
            1800);
        socket.setSoTimeout(4500);
        socket.startHandshake();
        out = new DataOutputStream(socket.getOutputStream());
        in =
            new BufferedReader(
                new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8));
      } catch (Exception e) {
        close();
        throw e;
      }
    }

    String post(JSONObject data) throws Exception {
      byte[] payload = data.put("key", token).toString().getBytes(StandardCharsets.UTF_8);
      out.writeInt(payload.length);
      out.write(payload);
      out.flush();
      String ack = in.readLine();
      if (!"Sent".equals(ack) && !"Paired".equals(ack)) throw new IOException();
      return ack;
    }

    public void close() throws IOException {
      socket.close();
    }
  }
}
