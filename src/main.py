import sys
import os
import termios
import copy
import atexit
import curses.ascii


class TermAttr:

    def __init__(self):

        fd = sys.stdin.fileno()
        attr = termios.tcgetattr(fd)

        self.orig_attr = copy.deepcopy(attr)

        self.iflag = attr[0]
        self.oflag = attr[1]
        self.cflag = attr[2]
        self.lflag = attr[3]
        self.ispeed = attr[4]
        self.ospeed = attr[5]
        self.cc = attr[6]

        self.fd = fd

    def return_attrs(self):
        return [self.iflag, self.oflag, self.cflag, self.lflag, self.ispeed, self.ospeed, self.cc]


def ctrl_key(key: bytes) -> bytes:
    return bytes(key and b'0x1f')

def die(s: str) -> None:
    print(s, file=sys.stderr)
    sys.exit(1)

def disable_raw_mode(term_attr: TermAttr) -> None:
    try:
        termios.tcsetattr(term_attr.fd, termios.TCSAFLUSH, term_attr.orig_attr)
    except Exception:
        die("tcseattr")

def enable_raw_mode(term_attr: TermAttr) -> None:
    atexit.register(disable_raw_mode, term_attr)
    term_attr.iflag &= ~(termios.BRKINT | termios.ICRNL | termios.INPCK | termios.ISTRIP | termios.IXON)
    term_attr.oflag &= ~(termios.OPOST)
    term_attr.cflag |= termios.CS8
    term_attr.lflag &= ~(termios.ECHO | termios.ICANON | termios.ISIG | termios.IEXTEN)
    term_attr.cc[termios.VMIN] = 0
    term_attr.cc[termios.VTIME] = 1

    try:
        termios.tcsetattr(term_attr.fd, termios.TCSAFLUSH, term_attr.return_attrs())
    except Exception:
        die("tcsetattr")

def main() -> None:

    term_attr = TermAttr()

    enable_raw_mode(term_attr)

    while True:
        data = b"0"
        try:
            data = os.read(term_attr.fd, 1)
        except Exception:
            die("read")


        if data == ctrl_key(b'q'):
            print()
            sys.exit(0)

        if curses.ascii.iscntrl(int.from_bytes(data)):
            print("\r\n", end="")
        else:
            print(data.decode(), "\r\n", end="")


if __name__ == "__main__":
    main()
