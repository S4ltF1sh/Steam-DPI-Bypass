import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.Socket
import java.net.URI
import java.net.URLEncoder
import java.net.UnknownHostException
import java.nio.charset.StandardCharsets
import java.util.concurrent.ConcurrentHashMap

// DNS-over-HTTPS JSON endpoints, addressed by IP so they never need the system
// resolver (which may be the poisoned one). Tried in order.
val dohEndpoints = listOf(
    "https://1.1.1.1/dns-query",
    "https://1.0.0.1/dns-query",
    "https://8.8.8.8/resolve",
)
val dohTimeoutMs = 5_000

data class DohCacheEntry(val ip: String, val expiresAtMs: Long)

val dohCache = ConcurrentHashMap<String, DohCacheEntry>()
val ipv4LiteralRegex = Regex("""^\d{1,3}(\.\d{1,3}){3}$""")
val dohAnswerRegex = Regex("""\{[^{}]*\}""")
val dohTypeRegex = Regex(""""type"\s*:\s*(\d+)""")
val dohDataRegex = Regex(""""data"\s*:\s*"([^"]*)"""")
val dohTtlRegex = Regex(""""TTL"\s*:\s*(\d+)""")

fun isIpLiteral(host: String): Boolean = ipv4LiteralRegex.matches(host) || host.contains(':')

/** True for answers a poisoned resolver returns instead of the real address. */
fun isSinkhole(addr: InetAddress): Boolean = addr.isLoopbackAddress || addr.isAnyLocalAddress

fun dohLookupIpv4(host: String): InetAddress? {
    val now = System.currentTimeMillis()
    dohCache[host]?.takeIf { it.expiresAtMs > now }?.let { return InetAddress.getByName(it.ip) }

    val name = URLEncoder.encode(host, "UTF-8")
    for (endpoint in dohEndpoints) {
        val body = try {
            val conn = URI.create("$endpoint?name=$name&type=A").toURL().openConnection() as HttpURLConnection
            conn.connectTimeout = dohTimeoutMs
            conn.readTimeout = dohTimeoutMs
            conn.setRequestProperty("Accept", "application/dns-json")
            conn.inputStream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
        } catch (_: Exception) {
            continue
        }

        val answers = body.substringAfter("\"Answer\"", "")
        for (match in dohAnswerRegex.findAll(answers)) {
            val obj = match.value
            if (dohTypeRegex.find(obj)?.groupValues?.get(1) != "1") continue
            val ip = dohDataRegex.find(obj)?.groupValues?.get(1) ?: continue
            if (!ipv4LiteralRegex.matches(ip)) continue
            val addr = InetAddress.getByName(ip)
            if (isSinkhole(addr)) continue
            val ttl = (dohTtlRegex.find(obj)?.groupValues?.get(1)?.toLongOrNull() ?: 60L).coerceIn(30L, 300L)
            dohCache[host] = DohCacheEntry(ip, now + ttl * 1000L)
            return addr
        }
    }
    return null
}

/**
 * Resolve [host] to a connectable address, preferring IPv4.
 *
 * Answers pointing at loopback/unspecified addresses (`127.0.0.1`, `::1`, `0.0.0.0`) are
 * treated as DNS poisoning. If the system resolver returns only such answers, the A record
 * is fetched over DNS-over-HTTPS instead, so users do not need to change their system DNS.
 */
fun resolveIpv4First(host: String): InetAddress {
    if (isIpLiteral(host)) return InetAddress.getByName(host)

    val candidates = try {
        InetAddress.getAllByName(host).toList()
    } catch (_: UnknownHostException) {
        emptyList()
    }

    val usable = candidates.filterNot(::isSinkhole)
    usable.firstOrNull { it is Inet4Address }?.let { return it }
    usable.firstOrNull()?.let { return it }

    return dohLookupIpv4(host)
        ?: throw UnknownHostException("$host (system DNS returned ${candidates.map { it.hostAddress }})")
}

fun readHttpHeader(input: InputStream): ByteArray? {
    val buf = ByteArrayOutputStream()
    var state = 0

    while (true) {
        val b = input.read()
        if (b == -1) return null
        buf.write(b)
        state = when {
            state == 0 && b == '\r'.code -> 1
            state == 1 && b == '\n'.code -> 2
            state == 2 && b == '\r'.code -> 3
            state == 3 && b == '\n'.code -> return buf.toByteArray()
            b == '\r'.code -> 1
            else -> 0
        }
        if (buf.size() > 65536) return null
    }
}

fun pipe(
    input: InputStream,
    output: OutputStream,
    targetSocket: Socket,
    splitFirstTls: Boolean,
    splitOffset: Int,
    splitDelayMs: Long,
) {
    val buf = ByteArray(65536)
    var firstChunk = true
    try {
        while (true) {
            val n = input.read(buf)
            if (n <= 0) break
            if (firstChunk && splitFirstTls && splitOffset > 0 && n > splitOffset && buf[0] == 0x16.toByte()) {
                output.write(buf, 0, splitOffset)
                output.flush()
                if (splitDelayMs > 0) Thread.sleep(splitDelayMs)
                output.write(buf, splitOffset, n - splitOffset)
                output.flush()
            } else {
                output.write(buf, 0, n)
                output.flush()
            }
            firstChunk = false
        }
    } catch (_: Exception) {
        // Connection closed or reset
    } finally {
        runCatching { targetSocket.shutdownOutput() }
    }
}
