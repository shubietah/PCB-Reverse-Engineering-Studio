"""Cross-process file locks (Windows and POSIX), standard library only.

file_lock(path) holds an OS-level exclusive lock on a separate "<path>.lock"
file for the duration of a with-block: fcntl.flock on Linux/macOS, msvcrt
byte-range locking on Windows. The OS releases the lock when the process
exits or crashes, so a stale lock file on disk never blocks anyone; the lock
file itself is left in place (deleting it would race with other processes).

Used for project saves (compare-and-swap on the project revision) and for
the cloud spending ledger (reserve/reconcile).
"""
import contextlib, os, time
from pathlib import Path

if os.name == 'nt':
    import msvcrt
else:
    import fcntl


class LockTimeout(TimeoutError):
    pass


def _try_lock(fd):
    try:
        if os.name == 'nt':
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd):
    if os.name == 'nt':
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def file_lock(path, timeout=30.0, poll=0.02):
    """Exclusive lock associated with `path` (the lock lives in path + '.lock'). Raises LockTimeout."""
    lock_path = Path(str(path) + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == 'nt' and os.fstat(fd).st_size == 0:
            os.write(fd, b'\0')  # msvcrt locks a byte range; make sure the byte exists
        deadline = time.monotonic() + timeout
        while not _try_lock(fd):
            if time.monotonic() > deadline:
                raise LockTimeout(f'{Path(path).name} is locked by another program (Studio window, web UI or script); try again')
            time.sleep(poll)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)
