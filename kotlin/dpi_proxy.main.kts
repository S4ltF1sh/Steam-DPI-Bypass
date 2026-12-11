#!/usr/bin/env kotlin
@file:Import("config.main.kts")
@file:Import("network.main.kts")
@file:Import("handler.main.kts")

import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.util.concurrent.Executors

val cfg = parseProxyArgs(args)
val domains = loadDomains(cfg.domainsPath)
val pacBytes = buildPacScript("${cfg.host}:${cfg.port}", domains, cfg.pacAll)

val pool = Executors.newCachedThreadPool()
val server = ServerSocket()

server.reuseAddress = true
server.bind(InetSocketAddress(InetAddress.getByName(cfg.host), cfg.port), 256)

val baseUrl = "http://${cfg.host}:${cfg.port}"
println(
    "DPI Bypass Proxy (Kotlin) listening on $baseUrl " +
        "(PAC: $baseUrl/proxy.pac, " +
        "split=${cfg.splitOffset}B, " +
        "delay=${cfg.splitDelayMs}ms)",
)

Runtime.getRuntime().addShutdownHook(
    Thread {
        runCatching { server.close() }
        pool.shutdownNow()
    },
)

while (!server.isClosed) {
    try {
        val client = server.accept()
        pool.submit {
            handleClient(client, cfg.splitOffset, cfg.splitDelayMs, pacBytes, cfg.verbose, pool)
        }
    } catch (_: Exception) {
        break
    }
}
