@file:Import("network.main.kts")

import java.net.InetSocketAddress
import java.net.Socket
import java.nio.charset.StandardCharsets
import java.util.concurrent.ExecutorService

fun handleClient(
    client: Socket,
    splitOffset: Int,
    splitDelayMs: Long,
    pacBytes: ByteArray,
    verbose: Boolean,
    pool: ExecutorService,
) {
    var remote: Socket? = null

    try {
        client.soTimeout = 10_000
        val clientIn = client.getInputStream()
        val clientOut = client.getOutputStream()

        val headerBytes = readHttpHeader(clientIn) ?: return
        client.soTimeout = 0

        val headerText = String(headerBytes, StandardCharsets.ISO_8859_1)
        val lines = headerText.split("\r\n")
        val parts = lines.firstOrNull()?.trim()?.split(Regex("\\s+")) ?: return
        if (parts.size < 3) return

        val method = parts[0].uppercase()
        val target = parts[1]

        val isPacRequest = (method == "GET" || method == "HEAD") &&
            (target == "/proxy.pac" || target == "/wpad.dat")

        if (isPacRequest) {
            val head = buildString {
                append("HTTP/1.1 200 OK\r\n")
                append("Content-Type: application/x-ns-proxy-autoconfig\r\n")
                append("Cache-Control: no-cache\r\n")
                append("Content-Length: ${pacBytes.size}\r\n")
                append("Connection: close\r\n\r\n")
            }.toByteArray(StandardCharsets.US_ASCII)
            clientOut.write(head)
            if (method == "GET") clientOut.write(pacBytes)
            clientOut.flush()
            return
        }

        if (method == "CONNECT") {
            val idx = target.lastIndexOf(':')
            val host = if (idx > 0) target.substring(0, idx) else target
            val port = if (idx > 0) target.substring(idx + 1).toIntOrNull() ?: 443 else 443

            val addr = try {
                resolveIpv4First(host)
            } catch (e: Exception) {
                if (verbose) System.err.println("[ERR] DNS $host:$port -> ${e.message}")
                clientOut.write("HTTP/1.1 502 Bad Gateway\r\n\r\n".toByteArray())
                clientOut.flush()
                return
            }

            remote = Socket()
            try {
                remote.tcpNoDelay = true
                remote.connect(InetSocketAddress(addr, port), 10_000)
            } catch (e: Exception) {
                if (verbose) System.err.println("[ERR] CONNECT $host:$port -> ${e.message}")
                clientOut.write("HTTP/1.1 502 Bad Gateway\r\n\r\n".toByteArray())
                clientOut.flush()
                return
            }

            if (verbose) println("[CONNECT] $host:$port (${addr.hostAddress})")

            clientOut.write("HTTP/1.1 200 Connection Established\r\n\r\n".toByteArray())
            clientOut.flush()

            val remoteIn = remote.getInputStream()
            val remoteOut = remote.getOutputStream()

            val f1 = pool.submit { pipe(clientIn, remoteOut, remote, true, splitOffset, splitDelayMs) }
            val f2 = pool.submit { pipe(remoteIn, clientOut, client, false, 0, 0) }
            f1.get()
            f2.get()
            return
        }

        if (!target.startsWith("http://")) {
            clientOut.write("HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n".toByteArray())
            clientOut.flush()
            return
        }

        val rest = target.substring(7)
        val slashIdx = rest.indexOf('/')
        val hostPort = if (slashIdx >= 0) rest.substring(0, slashIdx) else rest
        val path = if (slashIdx >= 0) rest.substring(slashIdx) else "/"
        val colonIdx = hostPort.lastIndexOf(':')
        val host = if (colonIdx > 0) hostPort.substring(0, colonIdx) else hostPort
        val port = if (colonIdx > 0) hostPort.substring(colonIdx + 1).toIntOrNull() ?: 80 else 80

        val addr = resolveIpv4First(host)
        remote = Socket()
        remote.connect(InetSocketAddress(addr, port), 10_000)

        val rebuilt = "$method $path HTTP/1.1\r\n" + lines.drop(1).joinToString("\r\n")
        val remoteOut = remote.getOutputStream()
        remoteOut.write(rebuilt.toByteArray(StandardCharsets.ISO_8859_1))
        remoteOut.flush()

        val f1 = pool.submit { pipe(clientIn, remoteOut, remote, false, 0, 0) }
        val f2 = pool.submit { pipe(remote.getInputStream(), clientOut, client, false, 0, 0) }
        f1.get()
        f2.get()
    } catch (_: Exception) {
        // Ignore broken client sockets
    } finally {
        runCatching { remote?.close() }
        runCatching { client.close() }
    }
}
