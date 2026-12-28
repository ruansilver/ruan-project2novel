#!/usr/bin/env python3
"""从唯一源码安装或核对 ruan-project2novel。只替换可辨认的历史版本。"""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


NAME = "ruan-project2novel"
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / NAME


def inventory(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"要求普通目录，拒绝缺失、链接或其他类型 {folder}")
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"拒绝链接 {path}")
        if folder == SOURCE and "__pycache__" in path.relative_to(folder).parts:
            continue
        if path.is_dir():
            if not any(path.iterdir()):
                raise ValueError(f"请先核对空目录 {path}")
        elif path.is_file():
            files[path.relative_to(folder).as_posix()] = path.read_bytes()
        else:
            raise ValueError(f"拒绝特殊文件 {path}")
    return files


def source():
    files = inventory(SOURCE)
    for name in files:
        if (name not in {"SKILL.md", "agents/openai.yaml", "scripts/project2novel.py"}
                and not (name.startswith(("references/", "templates/")) and name.endswith(".md"))):
            raise ValueError(f"源码中有非运行文件，请先核对 {name}")
    for name in ("SKILL.md", "agents/openai.yaml", "scripts/project2novel.py"):
        if name not in files:
            raise ValueError(f"源码缺少 {name}")
    for link in re.findall(r"\]\(([^)]+)\)", files["SKILL.md"].decode("utf-8")):
        if link not in files:
            raise ValueError(f"入口引用的资源缺失 {link}")
    return files


def git(*args):
    # 旧版的依据只来自维护仓。启动目录可能是另一工作树或 Git 钩子。
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_NAMESPACE", "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE"):
        env.pop(key, None)
    return subprocess.run(["git", "--no-replace-objects", "-C", str(ROOT), *args],
                          check=True, capture_output=True, env=env).stdout


def known_release(installed):
    """不依赖安装收据。只有完整内容等于本仓某个版本标签才可自动更换。"""
    if not (ROOT / ".git").exists():
        return False
    prefix = f"src/{NAME}/"
    for tag in git("tag", "--list", "v*").decode().splitlines():
        if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
            continue
        entries = git("ls-tree", "-r", "-z", f"refs/tags/{tag}", "--", prefix).split(b"\0")
        blobs = {}
        for item in filter(None, entries):
            info, name = item.decode().split("\t", 1)
            blobs[name[len(prefix):]] = info.split()[2]
        if (blobs.keys() == installed.keys()
                and all(git("cat-file", "blob", oid) == installed[k] for k, oid in blobs.items())):
            return True
    return False


def sync(parent, check):
    target = parent / NAME
    if parent.is_symlink() or target.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise ValueError(f"请使用普通目录，拒绝链接或冲突路径 {target}")
    dest = target.resolve()
    if dest == SOURCE or SOURCE in dest.parents or dest in SOURCE.parents:
        raise ValueError(f"安装目录与源码重叠 {target}")
    expected = source()
    actual = inventory(target) if target.exists() else {}
    if actual == expected:
        return f"已核验，内容一致 {target}"

    changes = []
    for name in sorted(actual.keys() | expected.keys()):
        if name not in actual:
            changes.append(f"缺失 {name}")
        elif name not in expected:
            changes.append(f"额外文件 {name}")
        elif actual[name] != expected[name]:
            changes.append(f"内容不同 {name}")
    if check:
        raise ValueError(f"{target} 与源码不一致\n" + "\n".join(changes))
    if actual and not known_release(actual):
        raise ValueError(f"{target} 有本地改动或版本无法识别，保留现场，请先移出备份\n" + "\n".join(changes))

    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=f".{NAME}-") as tmp:
        staged, old = Path(tmp) / NAME, Path(tmp) / "old"
        for name, content in expected.items():
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        if inventory(staged) != expected:
            raise ValueError(f"暂存副本不一致 {staged}")
        if target.exists():
            if inventory(target) != actual:
                raise ValueError(f"安装期间目录已变化，请核对 {target}")
            target.rename(old)
        try:
            staged.rename(target)
        except OSError:
            if old.exists():
                old.rename(target)
            raise
    return f"已{'更新' if actual else '安装'} {target}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skills-dir", required=True, type=Path, help="宿主扫描的 Skills 父目录")
    parser.add_argument("--check", action="store_true", help="只读核对，不安装或修改")
    args = parser.parse_args()
    try:
        print(sync(args.skills_dir.expanduser(), args.check))
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"安装检查失败，{exc}\n")


if __name__ == "__main__":
    main()
