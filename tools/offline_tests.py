"""Catch accidental real HTTP or SMTP connections in the unittest process."""

import sys
import unittest


def deny_network(event: str, args: tuple[object, ...]) -> None:
    if event in {"socket.connect", "socket.getaddrinfo", "smtplib.connect"}:
        raise AssertionError(f"Unexpected network access during tests ({event})")


if __name__ == "__main__":
    sys.addaudithook(deny_network)
    unittest.main(module=None, argv=["unittest", "discover", "-s", "tests", "-v"])
