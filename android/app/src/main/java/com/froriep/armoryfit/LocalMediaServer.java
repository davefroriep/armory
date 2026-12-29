package com.froriep.armoryfit;

import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Loopback-only HTTP byte-range server and proxy for streaming Android `content://` DCIM videos
 * and LAN `http://` OptiPlex clips inside the WebView `<video>` element without Mixed Content blocks
 * and with smooth byte-range scrubbing.
 */
final class LocalMediaServer {
    private static final int MAX_HEADER_BYTES = 16_384;
    private static final int STREAM_BUF_BYTES = 131_072; // 128 KB
    private static final int MAX_KEEPALIVE_REQUESTS = 64;

    private static final class Entry {
        final Uri uri;
        final String mime;

        Entry(Uri uri, String mime) {
            this.uri = uri;
            this.mime = mime;
        }
    }

    private static Context appContext;
    private static ServerSocket serverSocket;
    private static Thread acceptThread;
    private static ExecutorService connExec;
    private static volatile boolean running = false;
    private static volatile int boundPort = 0;

    private static final ConcurrentHashMap<String, Entry> tokens = new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<String, String> uriToToken = new ConcurrentHashMap<>();
    private static final ArrayDeque<String> tokenOrder = new ArrayDeque<>();

    private LocalMediaServer() {}

    static synchronized String register(Context c, Uri uri, String mime) throws IOException {
        if (appContext == null && c != null) {
            appContext = c.getApplicationContext();
        }
        ensureStarted();
        String key = uri.toString();
        String tok = uriToToken.get(key);
        if (tok == null || !tokens.containsKey(tok)) {
            tok = UUID.randomUUID().toString().replace("-", "");
            tokens.put(tok, new Entry(uri, (mime != null && !mime.isEmpty()) ? mime : "video/mp4"));
            uriToToken.put(key, tok);
            tokenOrder.addLast(key);
            while (tokens.size() > 256 && !tokenOrder.isEmpty()) {
                String oldKey = tokenOrder.removeFirst();
                String oldTok = uriToToken.remove(oldKey);
                if (oldTok != null) tokens.remove(oldTok);
            }
        }
        return "http://127.0.0.1:" + boundPort + "/media/" + tok + ".mp4";
    }

    private static synchronized void ensureStarted() throws IOException {
        if (running && serverSocket != null && !serverSocket.isClosed() && boundPort > 0) return;
        stop();
        ServerSocket ss = new ServerSocket();
        ss.setReuseAddress(true);
        ss.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0));
        serverSocket = ss;
        boundPort = ss.getLocalPort();
        running = true;
        connExec = Executors.newCachedThreadPool();
        acceptThread = new Thread(() -> acceptLoop(ss), "ArmoryLocalMediaAccept");
        acceptThread.setDaemon(true);
        acceptThread.start();
    }

    static synchronized void stop() {
        running = false;
        boundPort = 0;
        if (serverSocket != null) {
            try { serverSocket.close(); } catch (IOException ignored) {}
            serverSocket = null;
        }
        if (connExec != null) {
            connExec.shutdownNow();
            connExec = null;
        }
        if (acceptThread != null) {
            acceptThread.interrupt();
            acceptThread = null;
        }
        tokens.clear();
        uriToToken.clear();
        tokenOrder.clear();
    }

    private static void acceptLoop(ServerSocket ss) {
        while (running && !ss.isClosed()) {
            try {
                Socket sock = ss.accept();
                ExecutorService ex = connExec;
                if (ex != null && !ex.isShutdown()) {
                    ex.execute(() -> handleClient(sock));
                } else {
                    sock.close();
                }
            } catch (IOException ignored) {
                if (!running) break;
            }
        }
    }

    private static boolean hasVersionQuery(String urlOrPath) {
        if (urlOrPath == null) return false;
        int q = urlOrPath.indexOf('?');
        if (q < 0) return false;
        String query = urlOrPath.substring(q + 1);
        for (String pair : query.split("&")) {
            if (pair.startsWith("v=") && pair.length() > 2) return true;
            if (pair.startsWith("b=") && pair.length() > 2) return true;
        }
        return false;
    }

    private static void handleClient(Socket sock) {
        try {
            sock.setSoTimeout(15_000);
            sock.setTcpNoDelay(true);
            InputStream in = sock.getInputStream();
            OutputStream out = sock.getOutputStream();

            for (int reqNum = 0; running && reqNum < MAX_KEEPALIVE_REQUESTS && !sock.isClosed(); reqNum++) {
                String headerBlock = readHeaders(in);
                if (headerBlock == null) return;
                String[] lines = headerBlock.split("\r\n");
                if (lines.length == 0) return;

                String[] req = lines[0].split(" ");
                if (req.length < 2) {
                    sendEmpty(out, 400, "Bad Request", null, false);
                    return;
                }
                String method = req[0].toUpperCase();
                String rawPath = req[1];
                String httpVer = req.length >= 3 ? req[2].toUpperCase() : "HTTP/1.1";
                int q = rawPath.indexOf('?');
                String path = q >= 0 ? rawPath.substring(0, q) : rawPath;

                String rangeHdr = null;
                String connHdr = null;
                for (int i = 1; i < lines.length; i++) {
                    int colon = lines[i].indexOf(':');
                    if (colon <= 0) continue;
                    String k = lines[i].substring(0, colon).trim();
                    String v = lines[i].substring(colon + 1).trim();
                    if (k.equalsIgnoreCase("Range")) {
                        rangeHdr = v;
                    } else if (k.equalsIgnoreCase("Connection")) {
                        connHdr = v;
                    }
                }

                boolean clientKeepAlive = "HTTP/1.1".equals(httpVer)
                        ? (connHdr == null || !connHdr.toLowerCase().contains("close"))
                        : (connHdr != null && connHdr.toLowerCase().contains("keep-alive"));
                boolean allowKeepAlive = clientKeepAlive && (reqNum + 1 < MAX_KEEPALIVE_REQUESTS);

                if ("OPTIONS".equals(method)) {
                    sendEmpty(out, 204, "No Content", "Access-Control-Allow-Methods: GET, HEAD, OPTIONS\r\nAccess-Control-Allow-Headers: Range, Content-Type\r\n", allowKeepAlive);
                    if (!allowKeepAlive) return;
                    continue;
                }
                if (!"GET".equals(method) && !"HEAD".equals(method)) {
                    sendEmpty(out, 405, "Method Not Allowed", null, false);
                    return;
                }
                if (!path.startsWith("/media/")) {
                    sendEmpty(out, 404, "Not Found", null, allowKeepAlive);
                    if (!allowKeepAlive) return;
                    continue;
                }
                String tok = path.substring("/media/".length());
                if (tok.endsWith(".mp4")) tok = tok.substring(0, tok.length() - 4);
                Entry entry = tokens.get(tok);
                Context c = appContext;
                if (entry == null || c == null) {
                    sendEmpty(out, 404, "Not Found", null, allowKeepAlive);
                    if (!allowKeepAlive) return;
                    continue;
                }

                String scheme = entry.uri.getScheme();
                if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
                    boolean keep = proxyHttp(entry.uri.toString(), rawPath, entry.mime, method, rangeHdr, allowKeepAlive, out);
                    if (!keep) return;
                    continue;
                }

                try (ParcelFileDescriptor pfd = c.getContentResolver().openFileDescriptor(entry.uri, "r")) {
                    if (pfd == null) {
                        sendEmpty(out, 404, "Not Found", null, allowKeepAlive);
                        if (!allowKeepAlive) return;
                        continue;
                    }
                    long total = pfd.getStatSize();
                    if (total <= 0) total = querySize(c, entry.uri);

                    try (FileInputStream fis = new FileInputStream(pfd.getFileDescriptor())) {
                        if (total <= 0) {
                            try { total = fis.getChannel().size(); } catch (IOException ignored) {}
                        }
                        if (total <= 0) {
                            sendEmpty(out, 404, "Not Found", null, allowKeepAlive);
                            if (!allowKeepAlive) return;
                            continue;
                        }

                        long start = 0;
                        long end = total - 1;
                        boolean partial = false;
                        if (rangeHdr != null && rangeHdr.startsWith("bytes=")) {
                            try {
                                String spec = rangeHdr.substring("bytes=".length()).split(",")[0].trim();
                                int dash = spec.indexOf('-');
                                if (dash >= 0) {
                                    String sPart = spec.substring(0, dash).trim();
                                    String ePart = spec.substring(dash + 1).trim();
                                    if (sPart.isEmpty() && !ePart.isEmpty()) {
                                        long suffix = Long.parseLong(ePart);
                                        start = Math.max(0, total - suffix);
                                        end = total - 1;
                                        partial = true;
                                    } else if (!sPart.isEmpty()) {
                                        start = Long.parseLong(sPart);
                                        end = ePart.isEmpty() ? total - 1 : Math.min(total - 1, Long.parseLong(ePart));
                                        partial = true;
                                    }
                                }
                            } catch (NumberFormatException nfe) {
                                sendEmpty(out, 416, "Range Not Satisfiable", "Content-Range: bytes */" + total + "\r\n", allowKeepAlive);
                                if (!allowKeepAlive) return;
                                continue;
                            }
                        }

                        if (start < 0 || start >= total || end < start) {
                            sendEmpty(out, 416, "Range Not Satisfiable", "Content-Range: bytes */" + total + "\r\n", allowKeepAlive);
                            if (!allowKeepAlive) return;
                            continue;
                        }

                        long len = end - start + 1;
                        StringBuilder hdr = new StringBuilder();
                        hdr.append(partial ? "HTTP/1.1 206 Partial Content\r\n" : "HTTP/1.1 200 OK\r\n");
                        hdr.append("Content-Type: ").append(entry.mime).append("\r\n");
                        hdr.append("Accept-Ranges: bytes\r\n");
                        hdr.append("Content-Length: ").append(len).append("\r\n");
                        if (partial) {
                            hdr.append("Content-Range: bytes ").append(start).append('-').append(end).append('/').append(total).append("\r\n");
                        }
                        hdr.append("Cache-Control: no-store\r\n");
                        hdr.append("Access-Control-Allow-Origin: *\r\n");
                        if (allowKeepAlive) {
                            hdr.append("Connection: keep-alive\r\n");
                            hdr.append("Keep-Alive: timeout=15, max=").append(MAX_KEEPALIVE_REQUESTS).append("\r\n\r\n");
                        } else {
                            hdr.append("Connection: close\r\n\r\n");
                        }
                        out.write(hdr.toString().getBytes(StandardCharsets.US_ASCII));

                        long rem = len;
                        if ("GET".equals(method)) {
                            fis.getChannel().position(start);
                            byte[] buf = new byte[STREAM_BUF_BYTES];
                            while (rem > 0) {
                                int n = fis.read(buf, 0, (int) Math.min(buf.length, rem));
                                if (n < 0) break;
                                out.write(buf, 0, n);
                                rem -= n;
                            }
                        } else {
                            rem = 0;
                        }
                        out.flush();
                        if (!allowKeepAlive || rem > 0) return;
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            try { sock.close(); } catch (IOException ignored) {}
        }
    }

    private static boolean proxyHttp(
            String targetUrl,
            String rawPath,
            String fallbackMime,
            String method,
            String rangeHdr,
            boolean allowKeepAlive,
            OutputStream out
    ) throws IOException {
        HttpURLConnection conn = null;
        boolean headersSent = false;
        boolean bodyComplete = false;
        try {
            URL url = URI.create(targetUrl).toURL();
            conn = (HttpURLConnection) url.openConnection();
            conn.setInstanceFollowRedirects(true);
            conn.setConnectTimeout(5_000);
            conn.setReadTimeout(30_000);
            conn.setRequestMethod(method);
            if (rangeHdr != null && !rangeHdr.isEmpty()) {
                conn.setRequestProperty("Range", rangeHdr);
            }
            int code = conn.getResponseCode();
            String msg = conn.getResponseMessage();
            if (msg == null || msg.isEmpty()) msg = (code == 206 ? "Partial Content" : "OK");
            String ctype = conn.getContentType();
            if (ctype == null || ctype.isEmpty()) ctype = fallbackMime;
            String acceptRanges = conn.getHeaderField("Accept-Ranges");
            if (acceptRanges == null || acceptRanges.isEmpty()) acceptRanges = "bytes";
            String contentRange = conn.getHeaderField("Content-Range");
            long contentLen = conn.getContentLengthLong();

            boolean isVersionedStatic = (hasVersionQuery(targetUrl) || hasVersionQuery(rawPath))
                    && !targetUrl.contains("/tape/stream");
            boolean canKeepAlive = allowKeepAlive && (contentLen >= 0 || "HEAD".equals(method));

            StringBuilder hdr = new StringBuilder();
            hdr.append("HTTP/1.1 ").append(code).append(' ').append(msg).append("\r\n");
            hdr.append("Content-Type: ").append(ctype).append("\r\n");
            hdr.append("Accept-Ranges: ").append(acceptRanges).append("\r\n");
            if (contentLen >= 0) {
                hdr.append("Content-Length: ").append(contentLen).append("\r\n");
            }
            if (contentRange != null && !contentRange.isEmpty()) {
                hdr.append("Content-Range: ").append(contentRange).append("\r\n");
            }
            if (isVersionedStatic) {
                hdr.append("Cache-Control: private, max-age=86400, immutable\r\n");
            } else {
                hdr.append("Cache-Control: no-store\r\n");
            }
            hdr.append("Access-Control-Allow-Origin: *\r\n");
            if (canKeepAlive) {
                hdr.append("Connection: keep-alive\r\n");
                hdr.append("Keep-Alive: timeout=15, max=").append(MAX_KEEPALIVE_REQUESTS).append("\r\n\r\n");
            } else {
                hdr.append("Connection: close\r\n\r\n");
            }
            out.write(hdr.toString().getBytes(StandardCharsets.US_ASCII));
            out.flush();
            headersSent = true;

            long written = 0L;
            if ("GET".equals(method)) {
                InputStream bodyIn = (code >= 200 && code < 400) ? conn.getInputStream() : conn.getErrorStream();
                if (bodyIn != null) {
                    try (InputStream is = bodyIn) {
                        byte[] buf = new byte[STREAM_BUF_BYTES];
                        int n;
                        while ((n = is.read(buf)) >= 0) {
                            if (n > 0) {
                                out.write(buf, 0, n);
                                written += n;
                            }
                        }
                    }
                }
                bodyComplete = contentLen < 0 || written == contentLen;
            } else {
                bodyComplete = true;
            }
            out.flush();
            return canKeepAlive && bodyComplete;
        } catch (IOException e) {
            if (!headersSent) {
                sendEmpty(out, 502, "Bad Gateway", null, false);
            }
            return false;
        } finally {
            if (conn != null && !bodyComplete) {
                conn.disconnect();
            }
        }
    }

    private static long querySize(Context c, Uri uri) {
        try (Cursor cur = c.getContentResolver().query(uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (cur != null && cur.moveToFirst()) {
                int idx = cur.getColumnIndex(OpenableColumns.SIZE);
                if (idx >= 0) return cur.getLong(idx);
            }
        } catch (Exception ignored) {}
        return 0;
    }

    private static String readHeaders(InputStream in) throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream(512);
        int state = 0;
        while (buf.size() < MAX_HEADER_BYTES) {
            int b = in.read();
            if (b < 0) return null;
            buf.write(b);
            if (state == 0 && b == '\r') state = 1;
            else if (state == 1 && b == '\n') state = 2;
            else if (state == 2 && b == '\r') state = 3;
            else if (state == 3 && b == '\n') {
                return buf.toString(StandardCharsets.ISO_8859_1.name());
            } else {
                state = (b == '\r') ? 1 : 0;
            }
        }
        return null;
    }

    private static void sendEmpty(OutputStream out, int code, String reason, String extraHdrs, boolean keepAlive) throws IOException {
        StringBuilder sb = new StringBuilder();
        sb.append("HTTP/1.1 ").append(code).append(' ').append(reason).append("\r\n");
        sb.append("Access-Control-Allow-Origin: *\r\n");
        sb.append(keepAlive ? "Connection: keep-alive\r\n" : "Connection: close\r\n");
        if (extraHdrs != null) sb.append(extraHdrs);
        sb.append("Content-Length: 0\r\n\r\n");
        out.write(sb.toString().getBytes(StandardCharsets.US_ASCII));
        out.flush();
    }
}
