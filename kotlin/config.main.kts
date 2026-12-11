import java.io.File
import java.nio.charset.StandardCharsets

data class ProxyConfig(
    val host: String,
    val port: Int,
    val splitOffset: Int,
    val splitDelayMs: Long,
    val domainsPath: String,
    val pacAll: Boolean,
    val verbose: Boolean,
)

val defaultDomains = listOf(
    "steampowered.com",
    "steamcommunity.com",
    "steamstatic.com",
    "steamcontent.com",
    "steam-api.com",
    "steamgames.com",
    "valvesoftware.com",
    "akamaihd.net",
)

fun defaultDomainsPath(): String {
    val candidates = listOf(
        File("domains.txt"),
        File("..", "domains.txt"),
    )

    return candidates.firstOrNull { it.isFile }?.canonicalPath ?: "domains.txt"
}

fun loadDomains(path: String): List<String> {
    val file = File(path)

    if (!file.isFile) return defaultDomains

    val list = file
        .readLines(StandardCharsets.UTF_8)
        .map { it.trim().lowercase() }
        .filter { it.isNotEmpty() && !it.startsWith("#") }
        .map { it.trimStart('.') }

    return list.ifEmpty { defaultDomains }
}

fun buildPacScript(
    proxyAddr: String,
    domains: List<String>,
    pacAll: Boolean,
): ByteArray {
    val pac = if (pacAll) {
        """
        function FindProxyForURL(url, host) {
          if (isPlainHostName(host) ||
              shExpMatch(host, "*.local") ||
              isInNet(dnsResolve(host), "10.0.0.0", "255.0.0.0") ||
              isInNet(dnsResolve(host), "172.16.0.0", "255.240.0.0") ||
              isInNet(dnsResolve(host), "192.168.0.0", "255.255.0.0") ||
              isInNet(dnsResolve(host), "127.0.0.0", "255.0.0.0")) {
            return "DIRECT";
          }
          return "PROXY $proxyAddr; DIRECT";
        }
        """.trimIndent() + "\n"
    } else {
        val jsonArray = domains.joinToString(", ") { "\"$it\"" }
        """
        var DPI_DOMAINS = [$jsonArray];

        function FindProxyForURL(url, host) {
          host = host.toLowerCase();
          for (var i = 0; i < DPI_DOMAINS.length; i++) {
            var d = DPI_DOMAINS[i];
            if (host === d || dnsDomainIs(host, "." + d)) {
              return "PROXY $proxyAddr; DIRECT";
            }
          }
          return "DIRECT";
        }
        """.trimIndent() + "\n"
    }

    return pac.toByteArray(StandardCharsets.UTF_8)
}

fun parseProxyArgs(args: Array<String>): ProxyConfig {
    var host = "127.0.0.1"
    var port = 8899
    var splitOffset = 2
    var splitDelayMs = 2L
    var domainsPath = defaultDomainsPath()
    var pacAll = false
    var verbose = false

    var i = 0

    while (i < args.size) {
        when (args[i]) {
            "--host" -> if (i + 1 < args.size) host = args[++i]
            "--port" -> if (i + 1 < args.size) port = args[++i].toIntOrNull() ?: 8899
            "--split-offset" -> if (i + 1 < args.size) splitOffset = args[++i].toIntOrNull() ?: 2
            "--split-delay" ->
                if (i + 1 < args.size) {
                    val sec = args[++i].toDoubleOrNull() ?: 0.002
                    splitDelayMs = (sec * 1000.0).toLong().coerceAtLeast(0L)
                }
            "--domains" -> if (i + 1 < args.size) domainsPath = args[++i]
            "--pac-all" -> pacAll = true
            "-v", "--verbose" -> verbose = true
        }
        i++
    }

    return ProxyConfig(
        host = host,
        port = port,
        splitOffset = splitOffset,
        splitDelayMs = splitDelayMs,
        domainsPath = domainsPath,
        pacAll = pacAll,
        verbose = verbose,
    )
}
