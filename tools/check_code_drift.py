"""Report where the source tree and the installed copy have diverged.

The CLI runs from site-packages, which is a real directory here, not an editable
install. Durable fixes have been made in both places at different times, so a file
edited only in one is easy to create and hard to notice - twice today an edit was
started against a source file that was behind by a whole earlier fix.

Usage: check_code_drift.py [--quiet]
"""
import filecmp
import os
import sys

SRC = os.path.expanduser("~/karaoke-gen/karaoke_gen")
INSTALLED = os.path.expanduser(
    "~/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen"
)
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = (".pyc", ".pyo")


def walk(root):
    found = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(SKIP_SUFFIXES) or ".bak" in name:
                continue
            full = os.path.join(dirpath, name)
            found[os.path.relpath(full, root)] = full
    return found


def main():
    quiet = "--quiet" in sys.argv
    src = walk(SRC)
    inst = walk(INSTALLED)

    only_src = sorted(set(src) - set(inst))
    only_inst = sorted(set(inst) - set(src))
    differing = []
    for rel in sorted(set(src) & set(inst)):
        if not filecmp.cmp(src[rel], inst[rel], shallow=False):
            s, i = os.path.getmtime(src[rel]), os.path.getmtime(inst[rel])
            newer = "installed" if i > s else "source"
            differing.append((rel, newer))

    print(f"source    : {SRC}  ({len(src)} files)")
    print(f"installed : {INSTALLED}  ({len(inst)} files)")
    print()
    if differing:
        print(f"DIFFERING ({len(differing)}) - the running code is the installed copy:")
        for rel, newer in differing:
            print(f"  {rel}   (newer: {newer})")
    else:
        print("no differing files")
    if only_inst:
        print(f"\nonly in installed ({len(only_inst)}):")
        for rel in only_inst[:20]:
            print(f"  {rel}")
    if only_src:
        print(f"\nonly in source ({len(only_src)}):")
        for rel in only_src[:20]:
            print(f"  {rel}")

    if not quiet and differing:
        print("\nEdit both copies. Never run `pip install .` to sync - that direction")
        print("overwrites the installed copy, which is where the durable fixes live.")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
