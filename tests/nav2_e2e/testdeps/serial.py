"""Minimalny transport POSIX tty dla testu mostu UGV na PTY.

Workflow Nav2 nie instaluje pyserial. Ten modul jest wylacznie
zaleznoscia testowa: prawdziwy ugv_bridge nadal wykonuje cala swoja
logike i wymienia prawdziwe ramki JSON przez pare PTY z mockiem
ESP32. Implementuje tylko podzbior API pyserial uzywany przez most:
Serial(port, baud, timeout, write_timeout), write, readline, close.
Nie jest czescia produktu ani zamiennikiem pyserial na pojezdzie.
"""
import os
import select
import termios
import time
import tty


class SerialException(Exception):
    pass


class Serial:
    def __init__(self, port, baudrate=9600, timeout=None,
                 write_timeout=None, **_kwargs):
        self.port = port
        self.timeout = timeout
        self.write_timeout = write_timeout
        self._buffer = bytearray()
        try:
            self._fd = os.open(port, os.O_RDWR | os.O_NOCTTY |
                               os.O_NONBLOCK)
        except OSError as exc:
            raise SerialException(str(exc)) from exc
        try:
            if os.isatty(self._fd):
                tty.setraw(self._fd)
        except (OSError, termios.error):
            pass

    def write(self, data):
        if isinstance(data, str):
            data = data.encode()
        view = memoryview(data)
        deadline = None
        if self.write_timeout is not None:
            deadline = time.monotonic() + float(self.write_timeout)
        while view:
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    raise SerialException("write timeout")
            _r, writable, _x = select.select([], [self._fd], [], wait)
            if not writable:
                raise SerialException("write timeout")
            try:
                written = os.write(self._fd, view)
            except BlockingIOError:
                continue
            except OSError as exc:
                raise SerialException(str(exc)) from exc
            view = view[written:]
        return len(data)

    def readline(self, size=-1):
        deadline = None
        if self.timeout is not None:
            deadline = time.monotonic() + float(self.timeout)
        while True:
            newline = self._buffer.find(b"\n")
            if newline >= 0:
                end = newline + 1
                if size > 0:
                    end = min(end, size)
                out = bytes(self._buffer[:end])
                del self._buffer[:end]
                return out
            if size > 0 and len(self._buffer) >= size:
                out = bytes(self._buffer[:size])
                del self._buffer[:size]
                return out
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    out = bytes(self._buffer)
                    self._buffer.clear()
                    return out
            readable, _w, _x = select.select([self._fd], [], [], wait)
            if not readable:
                out = bytes(self._buffer)
                self._buffer.clear()
                return out
            try:
                chunk = os.read(self._fd, 4096)
            except BlockingIOError:
                continue
            except OSError as exc:
                raise SerialException(str(exc)) from exc
            if not chunk:
                out = bytes(self._buffer)
                self._buffer.clear()
                return out
            self._buffer.extend(chunk)

    def close(self):
        if getattr(self, "_fd", None) is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
