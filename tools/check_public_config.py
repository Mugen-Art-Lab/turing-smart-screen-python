# SPDX-License-Identifier: GPL-3.0-or-later
"""Protect the tracked default config against accidental user settings."""
import re
import subprocess
import sys

import yaml


class UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in mapping:
                raise ValueError("Duplicate configuration key")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


SAFE_ADDITIONS = {
    ("display", "USB_LOCATION_PATH"): "",
    ("display", "KEEP_RUNNING_ON_DISCONNECT"): False,
}


def validate_defaults(before_text, after_text):
    """Allow unchanged values and explicitly approved, inert schema defaults."""
    before = yaml.load(before_text, Loader=UniqueKeyLoader)
    after = yaml.load(after_text, Loader=UniqueKeyLoader)
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False

    def equal(old, new, path=()):
        if type(old) is not type(new):
            return False
        if isinstance(old, dict):
            if not old.keys() <= new.keys():
                return False
            for key, value in new.items():
                current = path + (key,)
                if key in old:
                    if not equal(old[key], value, current):
                        return False
                elif current not in SAFE_ADDITIONS or not equal(SAFE_ADDITIONS[current], value, current):
                    return False
            return True
        if isinstance(old, list):
            return len(old) == len(new) and all(equal(a, b, path) for a, b in zip(old, new))
        return old == new

    return equal(before, after)


def git_config(ref):
    if not re.fullmatch(r"[a-fA-F0-9]{40}", ref):
        raise ValueError("Expected an exact commit SHA")
    return subprocess.check_output(
        ["git", "show", ref + ":config.yaml"], encoding="utf-8"
    )


if __name__ == "__main__":
    try:
        valid = len(sys.argv) == 3 and validate_defaults(git_config(sys.argv[1]), git_config(sys.argv[2]))
    except (ValueError, TypeError, yaml.YAMLError, subprocess.SubprocessError):
        valid = False
    if not valid:
        # Never echo configuration values into public CI logs.
        sys.exit("Public config values changed outside the approved safe defaults. Review config.yaml.")
    print("Public configuration defaults validated.")
