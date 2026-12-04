"""Install or remove this checkout's skill link without replacing another installation."""

import argparse
import os
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--uninstall", action="store_true")
a = p.parse_args()
repo = Path(__file__).resolve().parent
root = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "skills"
link = root / "wiki-source"
if link.is_symlink() and link.resolve() == repo:
    if a.uninstall:
        link.unlink()
elif link.exists() or link.is_symlink():
    p.error("Another skill already uses that name; inspect it first")
elif not a.uninstall:
    root.mkdir(parents=True, exist_ok=True)
    link.symlink_to(repo, target_is_directory=True)
print("removed" if a.uninstall else link)
