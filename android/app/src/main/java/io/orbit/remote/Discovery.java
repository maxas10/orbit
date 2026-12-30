package io.orbit.remote;

import java.io.IOException;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

final class Discovery {
  private static final byte[] PREFIX = "ORBIT1 ".getBytes(StandardCharsets.US_ASCII);

  private static Set<InetAddress> destinations(String oldHost) throws IOException {
    // Loopback receivers are for local testing only.
    if (oldHost.startsWith("127."))
      return Collections.singleton(InetAddress.getByName("127.0.0.1"));
    Set<InetAddress> result = new LinkedHashSet<>();
    result.add(InetAddress.getByName("255.255.255.255"));
    Enumeration<NetworkInterface> interfaces = NetworkInterface.getNetworkInterfaces();
    while (interfaces != null && interfaces.hasMoreElements()) {
      NetworkInterface network = interfaces.nextElement();
      for (InterfaceAddress a : network.getInterfaceAddresses()) {
        if (a.getBroadcast() != null) result.add(a.getBroadcast());
      }
    }
    return result;
  }

  static String find(String oldHost, int port, String token)
      throws IOException, GeneralSecurityException {
    Mac mac = Mac.getInstance("HmacSHA256");
    mac.init(new SecretKeySpec(token.getBytes(StandardCharsets.US_ASCII), "HmacSHA256"));
    byte[] challenge = new byte[PREFIX.length + 16];
    new SecureRandom().nextBytes(challenge);
    System.arraycopy(PREFIX, 0, challenge, 0, PREFIX.length);
    byte[] request = Arrays.copyOf(challenge, challenge.length + mac.getMacLength());
    System.arraycopy(mac.doFinal(challenge), 0, request, challenge.length, mac.getMacLength());
    byte[] expected = mac.doFinal(request);
    Set<InetAddress> targets = destinations(oldHost);
    try (DatagramSocket udp = new DatagramSocket()) {
      udp.setBroadcast(true);
      byte[] buffer = new byte[expected.length + 1];
      for (int attempt = 0; attempt < 2; attempt++) {
        for (InetAddress target : targets) {
          try {
            udp.send(new DatagramPacket(request, request.length, target, port));
          } catch (IOException ignored) {
            // Another interface may still reach the Pi.
          }
        }
        long end = System.nanoTime() + 650_000_000L;
        while (true) {
          long remaining = end - System.nanoTime();
          if (remaining <= 0) break;
          udp.setSoTimeout((int) (remaining / 1_000_000) + 1);
          DatagramPacket packet = new DatagramPacket(buffer, buffer.length);
          try {
            udp.receive(packet);
          } catch (SocketTimeoutException done) {
            break;
          }
          if (packet.getPort() == port
              && packet.getLength() == expected.length
              && MessageDigest.isEqual(expected, Arrays.copyOf(buffer, expected.length)))
            return packet.getAddress().getHostAddress();
        }
      }
    }
    throw new SocketTimeoutException("Paired display is offline");
  }
}
