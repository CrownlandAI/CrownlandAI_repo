#!/usr/bin/env python3
import os
import sys
from pathlib import Path


def main():
    # Ensure the project root is on sys.path so the `server` package is importable
    this_file = Path(__file__).resolve()
    project_root = this_file.parent.parent  # /.../CrownlandAI_new/server
    repo_root = project_root.parent         # /.../CrownlandAI_new
    for candidate in (repo_root, project_root):
        if str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.crownland_site.crownland_site.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
