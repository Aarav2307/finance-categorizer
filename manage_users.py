"""
Accounts, managed from this computer.

Every account sees all of the data — there is one set of statements, answers
and Settle Up decisions, not one per person — so adding an account means
giving someone everything. The web sign-up only creates the first account;
after that, accounts are added and removed here, deliberately.

    python manage_users.py list
    python manage_users.py add EMAIL FIRST LAST      (asks for the password)
    python manage_users.py remove EMAIL [EMAIL ...]   (backs up first)

A removed account's logins stop working immediately: the server checks that
the account still exists on every request.
"""

from __future__ import annotations

import getpass
import sys

import backup
import main


def list_accounts() -> list[str]:
    return [u["email"] for u in main.load_users()]


def add(email: str, first: str, last: str, password: str) -> None:
    email = email.strip().lower()
    if not main._EMAIL_RE.match(email):
        raise ValueError("that isn't a valid email address")
    if len(password) < main.MIN_PASSWORD_LEN:
        raise ValueError(f"use a password of at least {main.MIN_PASSWORD_LEN} characters")
    if not first.strip() or not last.strip():
        raise ValueError("first and last name can't be blank")
    users = main.load_users()
    if any(u["email"] == email for u in users):
        raise ValueError(f"{email} already has an account")
    users.append({"email": email, "first_name": first.strip(), "last_name": last.strip(),
                  "phone": "", "hashed_password": main.hash_password(password)})
    main.save_users(users)


def remove(emails: list[str]) -> str:
    """Remove accounts, backing up first. Returns the backup's name."""
    wanted = {e.strip().lower() for e in emails}
    users = main.load_users()
    missing = wanted - {u["email"] for u in users}
    if missing:
        raise ValueError(f"no account for {', '.join(sorted(missing))}")
    if len(wanted) >= len(users):
        raise ValueError("that would remove every account, and nobody could log in")
    safety = backup.snapshot("before-remove-users").name
    main.save_users([u for u in users if u["email"] not in wanted])
    return safety


def _main(argv: list[str]) -> int:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if cmd == "list":
            for email in list_accounts():
                print(email)
            return 0
        if cmd == "add" and len(args) == 3:
            password = getpass.getpass("Password: ")
            if getpass.getpass("Again: ") != password:
                print("The passwords didn't match; nothing was changed.")
                return 1
            add(*args, password)
            print(f"Added {args[0].lower()}. Every account sees all of the data.")
            return 0
        if cmd == "remove" and args:
            safety = remove(args)
            print(f"Removed {', '.join(a.lower() for a in args)}. Backed up first: {safety}")
            return 0
    except (ValueError, backup.BackupError) as e:
        print(f"Error: {e}")
        return 1
    print("usage: python manage_users.py list | add EMAIL FIRST LAST | remove EMAIL [EMAIL ...]")
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
