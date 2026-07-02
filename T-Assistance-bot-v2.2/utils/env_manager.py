"""
==================================================
Environment Variable Manager
==================================================
"""

from pathlib import Path
import os


ENV_FILE = Path(".env")


def save_access_token(token):

    os.environ["KITE_ACCESS_TOKEN"] = token

    lines = []

    if ENV_FILE.exists():

        with open(ENV_FILE, "r") as file:
            lines = file.readlines()

    updated = False

    for i, line in enumerate(lines):

        if line.startswith("KITE_ACCESS_TOKEN="):

            lines[i] = f"KITE_ACCESS_TOKEN={token}\n"
            updated = True

    if not updated:

        lines.append(
            f"KITE_ACCESS_TOKEN={token}\n"
        )

    with open(ENV_FILE, "w") as file:

        file.writelines(lines)

    try:
        ENV_FILE.chmod(0o600)
    except OSError:
        pass

    return token
