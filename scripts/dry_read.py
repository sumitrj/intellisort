"""Walk an address and read every file the way the intake does, without touching the database.
usage: SOURCE_ROOT=/host/cvs SOURCE_HOST_DIR=/host/cvs uv run python scripts/dry_read.py "<address>" """
import hashlib
import sys
import time
from collections import Counter

from sieve.intake.formats import UnsupportedFile, to_markdown
from sieve.intake.read import identity
from sieve.intake.source import describe, files_of, resolve

address = sys.argv[1]
print("check:", {k: v for k, v in describe(address).items() if k != "sample"})
source, folder, _ = resolve(address)
files, how, bad, hashes, t = files_of(source, folder), Counter(), [], Counter(), time.time()
chars, named = [], 0
for f in files:
    data = source.read(f)
    hashes[hashlib.sha256(data).hexdigest()] += 1
    try:
        md, method = to_markdown(f.name, data)
    except UnsupportedFile as e:
        bad.append((f.ref, str(e)))
        continue
    except Exception as e:  # noqa: BLE001
        bad.append((f.ref, f"{type(e).__name__}: {e}"[:90]))
        continue
    how[method] += 1
    chars.append(len(md))
    named += bool(identity(md)[0])
print(f"read {sum(how.values())}/{len(files)} via {dict(how)} in {time.time() - t:.0f}s")
print(f"identical copies: {sum(n - 1 for n in hashes.values())} files are byte-identical to another")
print(f"chars median={sorted(chars)[len(chars) // 2]} max={max(chars)} over limit={sum(c > 9000 for c in chars)}")
for ref, why in bad[:10]:
    print("  FAILED", ref, "-", why)
