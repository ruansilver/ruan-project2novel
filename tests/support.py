import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAME = "ruan-project2novel"
SOURCE = ROOT / "src" / NAME
SCRIPT = SOURCE / "scripts" / "project2novel.py"
INSTALL = ROOT / "install" / "install.py"


def put(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return path


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file() and ".git" not in p.parts}


def git(root, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(root), "-c", "user.name=Fixture", "-c",
         "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", *args]
    )


def commit(root):
    git(root, "add", "-A", "--", ".")
    git(root, "commit", "-q", "-m", "fixture")
    return git(root, "rev-parse", "HEAD").decode().strip()


def snapshot(root):
    return (git(root, "rev-parse", "HEAD"), (root / ".git/index").read_bytes(),
            git(root, "status", "--porcelain=v1", "-zuall"), files(root))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="project2novel ")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def python(self, *args, code=0, cwd=None):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        run = subprocess.run([sys.executable, "-B", "-X", "utf8", *args],
                             env=env, cwd=cwd or self.tmp, capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return run
