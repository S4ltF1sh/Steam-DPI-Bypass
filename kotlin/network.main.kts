import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.Inet4Address
import java.net.InetAddress

fun resolveIpv4First(host: String): InetAddress {
    val all = InetAddress.getAllByName(host)
    val ipv4 = all.firstOrNull { it is Inet4Address && !it.isLoopbackAddress }

    if (ipv4 != null) return ipv4

    val nonLoopback = all.firstOrNull { !it.isLoopbackAddress }

    return nonLoopback ?: all.first()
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
            if (firstChunk && splitFirstTls && n > splitOffset && buf[0] == 0x16.toByte()) {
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
        runCatching { output.close() }
    }
}
