import contextlib
import http.client
import socket
import ssl
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

CERTDATA = Path(sys.argv.pop(1)).resolve() if __name__ == "__main__" else None
# An `openssl` command that can send a TLS 1.3 key update.
OPENSSL = sys.argv.pop(1) if __name__ == "__main__" and sys.argv[1:] else None
VERSIONS = (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3)


def contexts(version=None, no_ticket=()):
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(CERTDATA / "keycert3.pem")
    client = ssl.create_default_context(cafile=CERTDATA / "pycacert.pem")
    if version is not None:
        server.maximum_version = client.maximum_version = version
    for name, context in (("server", server), ("client", client)):
        if name in no_ticket:
            context.options |= ssl.OP_NO_TICKET
    return server, client


class Pair:
    """A client and a server joined by memory BIOs."""

    def __init__(self, version=None, first_data=b"", session=None, contexts_=None):
        self.server_context, self.client_context = contexts_ or contexts(version)
        self.to_server, self.to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.from_server, self.from_client = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.server = self.server_context.wrap_bio(
            self.to_server, self.from_server, server_side=True
        )
        self.client = self.client_context.wrap_bio(
            self.to_client, self.from_client, server_hostname="localhost", session=session
        )
        self.client_flight = b""
        waiting = [self.client, self.server]
        while waiting:
            for side in tuple(waiting):
                try:
                    side.do_handshake()
                except ssl.SSLWantReadError:
                    pass
                else:
                    waiting.remove(side)
                    if side is self.client and first_data:
                        write_all(side, first_data)
                self.move()

    def move(self):
        flight = self.from_client.read()
        self.client_flight += flight
        self.to_server.write(flight)
        self.to_client.write(self.from_server.read())


def write_all(side, data):
    view = memoryview(data)
    while view:
        view = view[side.write(view) :]


def read_available(side, size):
    """Return the data read and whether the peer's close was seen."""
    data = bytearray()
    while True:
        try:
            chunk = side.read(size)
        except ssl.SSLWantReadError:
            return bytes(data), False
        if not chunk:
            return bytes(data), True
        data += chunk


def connected_sockets(case, version=None):
    server_context, client_context = contexts(version)
    left, right = socket.socketpair()
    left.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
    accepted = []
    thread = threading.Thread(
        target=lambda: accepted.append(server_context.wrap_socket(left, server_side=True))
    )
    thread.start()
    client = client_context.wrap_socket(right, server_hostname="localhost")
    thread.join(30)
    server = accepted.pop()
    case.addCleanup(client.close)
    case.addCleanup(server.close)
    return client, server


class SSLTransferContract(unittest.TestCase):
    def test_small_reads_drain_large_arrivals(self):
        for version in VERSIONS:
            for size in (100, 16384, 65536):
                with self.subTest(version=version, size=size):
                    pair = Pair(version)
                    data = bytes(range(256)) * 1024
                    write_all(pair.client, data)
                    pair.move()
                    self.assertEqual(read_available(pair.server, size), (data, False))

    def test_data_that_arrives_with_the_handshake_is_kept(self):
        data = b"e" * 200000
        for size in (1000, 65536):
            with self.subTest(size=size):
                pair = Pair(first_data=data)
                self.assertEqual(read_available(pair.server, size), (data, False))

    def test_data_before_a_close_is_never_lost(self):
        server, client = contexts()
        # One native read takes about 18400 bytes, so these sizes put the
        # close_notify on both sides of its end.
        for length in range(18340, 18420, 3):
            with self.subTest(length=length):
                pair = Pair(contexts_=(server, client))
                data = b"d" * length
                write_all(pair.server, data)
                with self.assertRaises(ssl.SSLWantReadError):
                    pair.server.unwrap()
                pair.move()
                self.assertEqual(read_available(pair.client, 262144), (data, True))

    def test_data_before_an_abrupt_end_is_never_lost(self):
        for version in VERSIONS:
            for size in (1000, 65536):
                with self.subTest(version=version, size=size, transport="bio"):
                    pair = Pair(version)
                    data = b"d" * 300000
                    write_all(pair.server, data)
                    pair.move()
                    pair.to_client.write_eof()
                    received = bytearray()
                    with self.assertRaises(ssl.SSLEOFError):
                        while True:
                            received += pair.client.read(size)
                    self.assertEqual(received, data)
                with self.subTest(version=version, size=size, transport="socket"):
                    client, server = connected_sockets(self, version)
                    data = b"d" * 100000
                    server.sendall(data)
                    socket.socket.shutdown(server, socket.SHUT_WR)
                    received = bytearray()
                    while chunk := client.recv(size):
                        received += chunk
                    self.assertEqual(received, data)

    def test_unwrap_with_unread_data_fails_at_once(self):
        for version in VERSIONS:
            for length in (10, 20000, 100000):
                for closed in (False, True):
                    with self.subTest(version=version, length=length, closed=closed):
                        pair = Pair(version)
                        data = b"u" * length
                        write_all(pair.server, data)
                        if closed:
                            with self.assertRaises(ssl.SSLWantReadError):
                                pair.server.unwrap()
                        pair.move()
                        with self.assertRaises(ssl.SSLError) as caught:
                            pair.client.unwrap()
                        self.assertEqual(
                            caught.exception.reason, "APPLICATION_DATA_AFTER_CLOSE_NOTIFY"
                        )
                        # OpenSSL gives the data up; what is given must be whole.
                        received = bytearray()
                        with contextlib.suppress(ssl.SSLError):
                            while chunk := pair.client.read(1000):
                                received += chunk
                        self.assertIn(received, (b"", data))

    def test_socket_unwrap_neither_waits_nor_repeats(self):
        for version in VERSIONS:
            for timeout in (None, 5, 0):
                with self.subTest(version=version, timeout=timeout, unread=True):
                    client, server = connected_sockets(self, version)
                    server.sendall(b"u" * 100000)
                    client.settimeout(timeout)
                    with self.assertRaises(ssl.SSLError) as caught:
                        client.unwrap()
                    self.assertEqual(
                        caught.exception.reason, "APPLICATION_DATA_AFTER_CLOSE_NOTIFY"
                    )
                with self.subTest(version=version, timeout=timeout, unread=False):
                    client, server = connected_sockets(self, version)
                    server.setblocking(False)
                    with self.assertRaises(ssl.SSLWantReadError):
                        server.unwrap()
                    client.settimeout(timeout)
                    client.unwrap().sendall(b"plain")
                    self.assertEqual(server.unwrap().recv(5), b"plain")

    def test_bytes_after_a_close_stay_in_the_bio(self):
        for version in VERSIONS:
            for data in (b"", b"last"):
                with self.subTest(version=version, data=data):
                    pair = Pair(version)
                    write_all(pair.server, data)
                    with self.assertRaises(ssl.SSLWantReadError):
                        pair.server.unwrap()
                    pair.move()
                    pair.to_client.write(b"plain")
                    self.assertEqual(read_available(pair.client, 100), (data, True))
                    pair.client.unwrap()
                    self.assertEqual(pair.to_client.read(), b"plain")

    def test_data_before_an_alert_comes_first(self):
        for version in VERSIONS:
            for data in (b"", b"last words", b"l" * 20000):
                with self.subTest(version=version, length=len(data)):
                    pair = Pair(version)
                    write_all(pair.server, data)
                    pair.client.write(b"damaged")
                    record = bytearray(pair.from_client.read())
                    record[-1] ^= 1
                    pair.to_server.write(record)
                    with self.assertRaises(ssl.SSLError):
                        pair.server.read()
                    pair.move()
                    received = bytearray()
                    with self.assertRaises(ssl.SSLError) as caught:
                        while True:
                            received += pair.client.read(65536)
                    self.assertEqual(received, data)
                    self.assertIn("ALERT_BAD_RECORD_MAC", caught.exception.reason)

    def test_partial_read_leaves_the_rest_pending(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                pair = Pair(version)
                pair.server.write(bytes(range(100)))
                pair.move()
                self.assertEqual(pair.client.read(10), bytes(range(10)))
                self.assertEqual(pair.client.pending(), 90)
                self.assertEqual(pair.client.read(200), bytes(range(10, 100)))
                self.assertEqual(pair.client.pending(), 0)

    def test_message_callback_sees_tickets_before_the_data(self):
        for callback_set in ("before the handshake", "after the handshake"):
            with self.subTest(callback_set=callback_set):
                shared = contexts(ssl.TLSVersion.TLSv1_3)
                messages = []

                def callback(connection, direction, version, content, message, data, log=messages):
                    if content == 22:
                        log.append((direction, int(message)))

                if callback_set == "before the handshake":
                    shared[1]._msg_callback = callback
                pair = Pair(contexts_=shared)
                shared[1]._msg_callback = callback
                messages.clear()
                pair.server.write(b"data")
                pair.move()
                self.assertEqual(pair.client.read(1), b"d")
                # A connection keeps the callback that its context had at first.
                tickets = 2 if callback_set == "before the handshake" else 0
                self.assertEqual(messages, [("read", 4)] * tickets)
                self.assertEqual(pair.client.read(), b"ata")
                self.assertIsNotNone(pair.client.session)

    @unittest.skipIf(OPENSSL is None, "needs the path of an openssl command")
    def test_key_updates_between_data_in_one_arrival(self):
        server_context, _ = contexts(ssl.TLSVersion.TLSv1_3)
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        address = f"127.0.0.1:{listener.getsockname()[1]}"
        client = subprocess.Popen(
            [OPENSSL, "s_client", "-connect", address, "-tls1_3"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.addCleanup(client.communicate)
        self.addCleanup(client.kill)
        connection, _ = listener.accept()
        self.addCleanup(connection.close)
        connection.settimeout(30)
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        server = server_context.wrap_bio(incoming, outgoing, server_side=True)
        while True:
            try:
                server.do_handshake()
                break
            except ssl.SSLWantReadError:
                connection.sendall(outgoing.read())
                incoming.write(connection.recv(65536))
        connection.sendall(outgoing.read())
        # K asks for a key update in both directions, k sends one.
        for line in (b"first\n", b"K\n", b"second\n", b"k\n", b"third\n"):
            client.stdin.write(line)
            client.stdin.flush()
            time.sleep(0.3)
        incoming.write(connection.recv(65536))
        self.assertEqual(read_available(server, 4), (b"first\nsecond\nthird\n", False))
        server.write(b"under the new key\n")
        connection.sendall(outgoing.read())
        while line := client.stdout.readline():
            if b"under the new key" in line:
                break
        self.assertTrue(line)

    def test_one_thread_reads_while_another_writes(self):
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        block, blocks = b"d" * 16384, 400
        for version in VERSIONS:
            with self.subTest(version=version):
                client, server = connected_sockets(self, version)
                sys.setswitchinterval(1e-5)
                received, errors = [], []

                def run(work, sock, errors=errors):
                    try:
                        work(sock)
                    except OSError as error:
                        errors.append(error)
                        with contextlib.suppress(OSError):
                            sock.shutdown(socket.SHUT_RDWR)

                def send(sock):
                    for _ in range(blocks):
                        sock.sendall(block)

                def receive(sock, received=received):
                    count = 0
                    while count < blocks * len(block) and (data := sock.recv(5000)):
                        count += len(data)
                    received.append(count)

                threads = [
                    threading.Thread(target=run, args=(work, sock), daemon=True)
                    for sock in (client, server)
                    for work in (receive, send)
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(10)
                self.assertEqual(errors, [])
                self.assertEqual(received, [blocks * len(block)] * 2)

    def test_bio_write_takes_all_data(self):
        data = b"w" * 300000
        pair = Pair()
        self.assertEqual(pair.client.write(data), len(data))
        self.assertEqual(pair.client.write(memoryview(data).cast("I")), len(data))
        self.assertEqual(pair.client.write(b""), 0)
        pair.move()
        self.assertEqual(read_available(pair.server, 65536), (data * 2, False))

    def test_blocking_socket_send_takes_all_data_and_nonblocking_does_not_wait(self):
        server_context, client_context = contexts()
        left, right = socket.socketpair()
        data = b"s" * 3000000
        received = []

        def serve():
            with (
                contextlib.suppress(ConnectionError),
                server_context.wrap_socket(left, server_side=True) as server,
            ):
                while chunk := server.recv(65536):
                    received.append(chunk)

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            with client_context.wrap_socket(right, server_hostname="localhost") as client:
                self.assertEqual(client.send(data), len(data))
                client.sendall(data)
        finally:
            thread.join(30)
        self.assertEqual(sum(map(len, received)), 2 * len(data))

        client, _ = connected_sockets(self)
        client.setblocking(False)
        with self.assertRaises(ssl.SSLWantWriteError):
            while True:
                self.assertGreater(client.send(data), 0)

    def test_handshake_can_be_told_to_block(self):
        server_context, client_context = contexts()
        left, right = socket.socketpair()

        def serve():
            time.sleep(0.1)
            with (
                contextlib.suppress(ConnectionError),
                server_context.wrap_socket(left, server_side=True) as server,
            ):
                server.recv(1)

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            with client_context.wrap_socket(
                right, server_hostname="localhost", do_handshake_on_connect=False
            ) as client:
                client.setblocking(False)
                with self.assertRaises(ssl.SSLWantReadError):
                    client.do_handshake()
                client.do_handshake(True)
                self.assertEqual(client.gettimeout(), 0)
                self.assertIsNotNone(client.version())
                # The form that a subclass such as pip's truststore uses.
                client.do_handshake(block=False)
        finally:
            thread.join(30)

    def test_no_ticket_and_no_renegotiation_options(self):
        # urllib3, and so requests, sets OP_NO_TICKET on every context.
        context = ssl.create_default_context()
        for option in (ssl.OP_NO_TICKET, ssl.OP_NO_RENEGOTIATION):
            with self.subTest(option=option):
                context.options |= option
                self.assertTrue(context.options & option)
                context.options &= ~option
                self.assertFalse(context.options & option)

    def test_client_without_tickets_offers_no_ticket_extension(self):
        extension = (35).to_bytes(2) + (0).to_bytes(2)
        for no_ticket, offered in (((), True), (("client",), False)):
            with self.subTest(no_ticket=no_ticket):
                pair = Pair(contexts_=contexts(ssl.TLSVersion.TLSv1_2, no_ticket))
                self.assertEqual(extension in client_hello_extensions(pair.client_flight), offered)

    def test_sessions_resume_with_and_without_tickets(self):
        for version in VERSIONS:
            for no_ticket in ((), ("client",), ("server",), ("client", "server")):
                with self.subTest(version=version, no_ticket=no_ticket):
                    shared = contexts(version, no_ticket)
                    first = Pair(contexts_=shared)
                    first.server.write(b"hello")
                    first.move()
                    self.assertEqual(first.client.read(5), b"hello")
                    session = first.client.session
                    self.assertIsNotNone(session)
                    if version == ssl.TLSVersion.TLSv1_2:
                        self.assertEqual(session.has_ticket, not no_ticket)
                    second = Pair(contexts_=shared, session=session)
                    self.assertTrue(second.client.session_reused)

    def test_https_client_uploads_a_large_body(self):
        server_context, client_context = contexts()
        body = b"b" * 5000000
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        lengths = []

        def serve():
            connection, _ = listener.accept()
            with server_context.wrap_socket(connection, server_side=True) as server:
                with server.makefile("rb") as stream:
                    while stream.readline() not in (b"\r\n", b""):
                        pass
                    lengths.append(len(stream.read(len(body))))
                server.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            client = http.client.HTTPSConnection(
                "localhost", listener.getsockname()[1], context=client_context, timeout=30
            )
            client.request("POST", "/", body)
            self.assertEqual(client.getresponse().read(), b"ok")
            client.close()
        finally:
            thread.join(30)
        self.assertEqual(lengths, [len(body)])


def client_hello_extensions(flight):
    """Return the extensions block of the ClientHello that starts the flight."""
    hello = memoryview(flight)[5 + 4 + 2 + 32 :]
    hello = hello[1 + hello[0] :]
    hello = hello[2 + int.from_bytes(hello[:2]) :]
    hello = hello[1 + hello[0] :]
    return bytes(hello[2 : 2 + int.from_bytes(hello[:2])])


if __name__ == "__main__":
    unittest.main()
