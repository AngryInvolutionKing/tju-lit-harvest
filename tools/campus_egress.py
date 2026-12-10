"""Loopback HTTP/HTTPS proxy that pins upstream sockets to one campus WLAN interface.

Supports both CONNECT (HTTPS) and plain absolute-form HTTP requests, so a browser
pointed at this proxy can also reach on-campus http pages such as the login portal.
"""

import argparse
import asyncio
import ipaddress
import logging
import socket
import struct
from urllib.parse import urlsplit


LISTEN_HOST = "127.0.0.1"
IP_UNICAST_IF = 31
CONNECT_TIMEOUT = 12
IDLE_TIMEOUT = 150


async def dial(host, port, interface, source):
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
    for address in dict.fromkeys(item[4] for item in addresses):
        if not ipaddress.IPv4Address(address[0]).is_global:
            continue
        upstream = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            upstream.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack("!I", interface))
            upstream.bind((source, 0))
            upstream.setblocking(False)
            await loop.sock_connect(upstream, address)
            return await asyncio.open_connection(sock=upstream)
        except OSError as error:
            logging.info("%s via %s: %s", host, address[0], error)
            upstream.close()
        except BaseException:
            upstream.close()
            raise
    raise OSError("No reachable public IPv4 address through campus WLAN")


async def relay(reader, writer):
    while data := await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT):
        writer.write(data)
        await asyncio.wait_for(writer.drain(), IDLE_TIMEOUT)
    if writer.can_write_eof():
        writer.write_eof()


async def reply(writer, status):
    writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n".encode("ascii"))
    await writer.drain()


async def proxy_client(reader, writer, interface, source):
    upstream_writer = None
    relays = []
    try:
        request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 8)
        head, _, body = request.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        method, target, version = lines[0].decode("ascii").split()

        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            if not host or port != "443":
                await reply(writer, "405 Method Not Allowed")
                return
            try:
                upstream_reader, upstream_writer = await asyncio.wait_for(
                    dial(host, 443, interface, source), CONNECT_TIMEOUT)
            except (OSError, TimeoutError) as error:
                logging.warning("CONNECT %s failed: %s", host, error or type(error).__name__)
                await reply(writer, "502 Bad Gateway")
                return
            logging.info("CONNECT %s via if=%d source=%s", host, interface,
                         upstream_writer.get_extra_info("sockname")[0])
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            relays = [asyncio.create_task(relay(reader, upstream_writer)),
                      asyncio.create_task(relay(upstream_reader, writer))]
            await asyncio.gather(*relays)
            return

        # Plain HTTP proxying (absolute-form request URI) so a browser can reach an
        # on-campus page such as the SRUN portal through this campus-bound proxy.
        if version not in {"HTTP/1.0", "HTTP/1.1"} or not target.lower().startswith("http://"):
            await reply(writer, "405 Method Not Allowed")
            return
        parsed = urlsplit(target)
        host = parsed.hostname
        port = parsed.port or 80
        if not host:
            await reply(writer, "400 Bad Request")
            return
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        rebuilt = [f"{method} {path} {version}".encode("ascii")]
        for line in lines[1:]:
            if line.lower().startswith(b"proxy-connection"):
                continue
            rebuilt.append(line)
        payload = b"\r\n".join(rebuilt) + b"\r\n\r\n" + body
        try:
            upstream_reader, upstream_writer = await asyncio.wait_for(
                dial(host, port, interface, source), CONNECT_TIMEOUT)
        except (OSError, TimeoutError) as error:
            logging.warning("%s %s failed: %s", method, host, error or type(error).__name__)
            await reply(writer, "502 Bad Gateway")
            return
        logging.info("%s http://%s via if=%d source=%s", method, host, interface,
                     upstream_writer.get_extra_info("sockname")[0])
        upstream_writer.write(payload)
        await upstream_writer.drain()
        relays = [asyncio.create_task(relay(reader, upstream_writer)),
                  asyncio.create_task(relay(upstream_reader, writer))]
        await asyncio.gather(*relays)
    except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass
    finally:
        for task in relays:
            task.cancel()
        writer.close()
        if upstream_writer is not None:
            upstream_writer.close()
        if relays:
            await asyncio.gather(*relays, return_exceptions=True)


async def serve(interface, source, port):
    async def handle(reader, writer):
        await proxy_client(reader, writer, interface, source)

    async with await asyncio.start_server(handle, LISTEN_HOST, port, limit=16384) as server:
        logging.info("campus-egress at http://%s:%d, WLAN if=%d source=%s", LISTEN_HOST, port, interface, source)
        await server.serve_forever()


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--interface", type=int, required=True, help="WLAN IPv4 interface index")
    args.add_argument("--source", type=ipaddress.IPv4Address, required=True, help="Current WLAN IPv4 address")
    args.add_argument("--port", type=int, default=8898)
    args.add_argument("--subnet", default="172.18.0.0/16",
                      help="Only accept a source address inside this subnet (default: %(default)s)")
    config = args.parse_args()
    if config.source not in ipaddress.IPv4Network(config.subnet):
        args.error("The WLAN source %s is not inside --subnet %s" % (config.source, config.subnet))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(serve(config.interface, str(config.source), config.port))

