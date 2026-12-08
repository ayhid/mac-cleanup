"""Write the release version into .claude-plugin/plugin.json."""

import re
import sys

VERSION = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z]+(\.[0-9A-Za-z]+)*)?")


def set_version(path, version):
    if not VERSION.fullmatch(version):
        raise ValueError("not a version: %r" % version)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    # Replace in place so the file keeps its formatting.
    text, count = re.subn(r'("version":\s*")[^"]*(")', r"\g<1>%s\g<2>" % version, text)
    if count != 1:
        raise ValueError("expected one version field in %s, found %d" % (path, count))
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


if __name__ == "__main__":
    set_version(".claude-plugin/plugin.json", sys.argv[1])
