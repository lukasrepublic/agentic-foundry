#!/usr/bin/env python3
"""foundry-authorize - RETIRED in 1.20.0. Prints the retirement message and exits 0. Writes nothing.

Spec authorization and signing no longer exist. A spec is READY when it meets the Definition of
Ready (/foundry:spec-review plus structural lint) and is committed.
"""
import sys

MESSAGE = (
    "/foundry:authorize is retired in 1.20.0: there is no signature, hash freeze, auth_seq or amendment re-freeze. "
    "Run /foundry:spec-review, fix the spec to the Definition of Ready, and commit it. "
    "Committed and Ready is the gate. A shipped spec is a frozen record; a later change gets a new spec."
)


def main() -> int:
    print(MESSAGE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
