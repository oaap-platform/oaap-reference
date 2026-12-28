"""One time for a whole call, however slowly the other side answers -- for the
services that post to apps and partners (hooks, bus)."""
import contextlib
import socket
import threading


class _Line:
    """A second handle on the connection in use: TLS takes the socket over,
    this one can still end the connection."""
    sock = None
    late = False

    def hold(self, sock):
        self.sock = sock.dup()
        if self.late:                 # the time was over before it stood
            self.cut()
        return sock

    def cut(self):
        self.late = True
        if self.sock is not None:
            with contextlib.suppress(OSError):
                self.sock.shutdown(socket.SHUT_RDWR)


@contextlib.contextmanager
def bounded(total):
    """The socket's timeout counts from byte to byte, so an answer that
    trickles would hold the service for ever (CS 1351): after `total`
    seconds the connection is ended from here."""
    line = _Line()
    watch = threading.Timer(total, line.cut)
    watch.daemon = True
    watch.start()
    try:
        try:
            yield line
        except Exception:
            if not line.late:
                raise
        if line.late:
            raise TimeoutError(f"no complete answer within {total:.0f} s")
    finally:
        watch.cancel()
        watch.join()
        if line.sock is not None:
            line.sock.close()
