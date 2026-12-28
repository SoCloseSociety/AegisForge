"""Sentinel OS extension: turns the read-only page into one that can act.

Copy to the desktop's Aegis extension folder (ext.d). The name matters: extensions load in
alphabetical order and this one must come last (see macmon_core/local_actions.py, which holds
the five gates and the list of allowed actions). Remove the file to go back to read-only.

Notifications open the right page with, in the machine's Aegis policy:
    "notify_env": {"SENTINEL_NOTIFY_APP": "Aegis", "SENTINEL_NOTIFY_OPEN": "aegis-app --page {page}"}
"""


def register(app_webui):
    from macmon_core import local_actions
    local_actions.register(app_webui)
