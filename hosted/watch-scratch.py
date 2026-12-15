"""Guard deployment scratch independently of Shiny. Only directory metadata is read."""
import os
import stat
import sys
import time

ROOT = "/tmp/bsr-hosted"
BYTE_BUDGET = 64 * 1024 * 1024
ENTRY_BUDGET = 4096
PERIOD = 1.0
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class BudgetExceeded(Exception):
    pass


def measure(root_fd):
    """Count directory entries conservatively and both logical and allocated size."""
    used = entries = 0
    device = os.fstat(root_fd).st_dev

    def account(item):
        nonlocal entries, used
        if item.st_dev != device:
            raise OSError("unexpected mount")
        entries += 1
        used += max(item.st_size, item.st_blocks * 512)
        if entries > ENTRY_BUDGET:
            raise BudgetExceeded("entries", used, entries)
        if used > BYTE_BUDGET:
            raise BudgetExceeded("bytes", used, entries)

    def walk(fd):
        with os.scandir(fd) as children:
            for child in children:
                try:
                    item = child.stat(follow_symlinks=False)
                    account(item)
                    if stat.S_ISDIR(item.st_mode):
                        nested = os.open(child.name, DIRECTORY, dir_fd=fd)
                        try:
                            if os.fstat(nested).st_dev != device:
                                raise OSError("unexpected mount")
                            walk(nested)
                        finally:
                            os.close(nested)
                except (FileNotFoundError, NotADirectoryError):
                    continue  # Concurrent retirement during legitimate session cleanup.

    account(os.fstat(root_fd))
    walk(root_fd)
    return used, entries


def stopped(pid):
    # Kernel process state distinguishes a stopped worker from active computation.
    try:
        with open(f"/proc/{pid}/status", encoding="ascii") as status:
            return any(line.startswith("State:") and line.split()[1] in ("T", "t")
                       for line in status)
    except FileNotFoundError:
        return False  # Child exit and its status belong to the supervisor.


def main(worker):
    stopped_samples = 0
    fd = os.open(ROOT, DIRECTORY)
    try:
        while True:
            measure(fd)
            stopped_samples = stopped_samples + 1 if stopped(worker) else 0
            if stopped_samples >= 3:
                print("Hosted R worker remained stopped.", flush=True)
                return 75
            time.sleep(PERIOD)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        code = main(int(sys.argv[1]))
    except BudgetExceeded as error:
        kind, used, entries = error.args
        print(f"Hosted scratch {kind} budget exceeded.", flush=True)
        print(f"Hosted scratch observed bytes={used} entries={entries}.", flush=True)
        code = 73
    except (OSError, RecursionError):
        print("Hosted scratch inspection failed.", flush=True)
        code = 73
    sys.exit(code)
