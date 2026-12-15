"""Construct a verified named build context for the single approved source."""
import argparse
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "validation"))
import release_source as source

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
mode = parser.add_mutually_exclusive_group(required=True)
mode.add_argument("--checkout", type=Path)
mode.add_argument("--public", action="store_true")
args = parser.parse_args()
with tempfile.TemporaryDirectory() as tmp:
    repo = args.checkout
    if args.public:
        repo = Path(tmp) / "package.git"
        source.clone_devel(root, repo)
    source.prepare_package(repo, args.output, (root / source.PIN).read_bytes(), source.APPROVED_PACKAGE)
print("Verified package", source.APPROVED_PACKAGE, source.ARCHIVE_HASH)
