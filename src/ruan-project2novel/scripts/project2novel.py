#!/usr/bin/env python3
"""检查小说仓或从一个 Git 提交导出本地 Markdown 读本。"""

import argparse
import html
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
from typing import NamedTuple
from urllib.parse import unquote


COVER = "README.md"
INDEX = "读后索引.md"
CHAPTER = re.compile(r"正文/(C[0-9]{3,})\.md")
ENTRY = re.compile(r"- \[([^\[\]\n]+)\]\((正文/C[0-9]{3,}\.md)\)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


class Problem(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def git(root, *args):
    run = subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(root),
         "-c", "core.warnAmbiguousRefs=true", *args],
        capture_output=True, env=dict(os.environ, LC_ALL="C"),
    )
    if args[0] == "rev-parse" and b"ambiguous" in run.stderr:
        raise Problem("稿本名称不唯一，请用完整提交号、refs/heads/分支或 refs/tags/标签", 3)
    if run.returncode:
        message = run.stderr.decode("utf-8", "replace").strip()
        raise Problem(f"{root} 的 Git {args[0]} 失败，请核对仓库与版本。{message}", 3)
    return run.stdout


class Book:
    """按同一个来源列章、读文本、取二进制文件。提交模式只按对象 ID 读取。"""

    def __init__(self, root, rev):
        self.root = root.expanduser().resolve()
        if not self.root.is_dir():
            raise Problem(f"--book 请指定存在的小说 Git 根目录，收到 {self.root}", 2)
        top = git(self.root, "rev-parse", "--show-toplevel")
        if Path(os.fsdecode(top.rstrip(b"\r\n"))).resolve() != self.root:
            raise Problem(f"{self.root} 不是小说仓根，请将 --book 指向独立 Git 根", 2)
        self.rev = rev
        self.tree = {}
        if rev != "WORKTREE":
            oid = git(self.root, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}")
            self.rev = oid.decode("ascii").strip()
            for record in git(self.root, "ls-tree", "-r", "-z", self.rev).split(b"\0"):
                if record:
                    info, name = record.split(b"\t", 1)
                    mode, _, blob = info.decode("ascii").split()
                    self.tree[name.decode("utf-8")] = blob if mode.startswith("100") else None

    def has_index(self):
        if self.rev != "WORKTREE":
            return INDEX in self.tree
        return os.path.lexists(self.root / INDEX)

    def chapters(self):
        if self.rev != "WORKTREE":
            return {name for name in self.tree if re.fullmatch(r"正文/[^/]+\.md", name)}
        folder = self.root / "正文"
        if folder.is_symlink():
            raise Problem("正文 不能是链接，请使用小说仓内的普通目录")
        return {f"正文/{p.name}" for p in folder.glob("*.md")}

    def read(self, name):
        if self.rev != "WORKTREE":
            if name not in self.tree:
                raise Problem(f"缺少 {name}，请核对该提交的路径")
            blob = self.tree[name]
            if not blob:
                raise Problem(f"{name} 不是普通文件，请勿引用链接或嵌套仓")
            return git(self.root, "cat-file", "blob", blob)
        path = self.root
        for part in name.split("/"):
            path /= part
            if path.is_symlink():
                raise Problem(f"{name} 经过符号链接，请改用仓内普通文件")
        if not path.is_file():
            raise Problem(f"缺少 {name}，请检查文件或链接")
        return path.read_bytes()

    def text(self, name):
        try:
            return self.read(name).decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            raise Problem(f"{name} 请保存为 UTF-8") from None


def lines(text, page):
    """保留行号。围栏内的文字不充当标题、目录项或链接。"""
    fence = None
    indented = True
    for number, line in enumerate(text.split("\n"), 1):
        if not fence and indented and line.startswith(("    ", "\t")):
            continue
        indented = not line.strip()
        match = FENCE.match(line)
        if match:
            marker, tail = match.groups()
            if fence is None:
                fence = marker
                start = number
                continue
            if marker[0] == fence[0] and len(marker) >= len(fence) and not tail.strip():
                fence = None
                continue
        if fence is None:
            yield number, line
    if fence:
        raise Problem(f"{page}:{start} 代码围栏未闭合，请补齐结束标记")


class Chapter(NamedTuple):
    number: str
    title: str
    path: str
    volume: str
    line: int


def plain(title):
    return (title and title == title.strip()
            and not re.search(r"[\[\]<>`\\]|!\(|\*.+\*|~~|__.+__", title))


def contents(book, warnings):
    text = book.text(COVER)
    title = text.split("\n", 1)[0]
    if not title.startswith("# ") or not plain(title[2:]):
        raise Problem("README.md:1 首行应为 # 纯文本书名")
    start = next((n for n, line in lines(text, COVER) if line == "## 目录"), None)
    if start is None:
        raise Problem("README.md 缺少独立的 ## 目录，请置于前言之后")
    source = text.split("\n")
    rows = []
    seen = set()
    volume = ""
    for n, line in enumerate(source[start:], start + 1):
        if not line.strip():
            continue
        if line.startswith("### ") and plain(line[4:]):
            volume = line
            continue
        match = ENTRY.fullmatch(line)
        if not match or not plain(match[1]):
            raise Problem(f"README.md:{n} 目录只允许空行、### 卷名或 - [纯文本章名](正文/C001.md)，请检查章路径")
        name, path = match.groups()
        number = CHAPTER.fullmatch(path)[1]
        if number in seen:
            raise Problem(f"README.md:{n} 章号 {number} 重复，请核对目录")
        seen.add(number)
        rows.append(Chapter(number, name, path, volume, n))
    if not rows:
        warnings.append("README.md 目录为空，落稿后请补入章节")
    for path in sorted(book.chapters() - {row.path for row in rows}):
        warnings.append(f"{path} 未登记到目录，读本将忽略它")
    return title, "\n".join(source[:start - 1]), rows


# 支持单行内联链接。无法确定读本范围的本地嵌入不做猜测。
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
LINK = re.compile(r'!?\[[^\[\]]*\]\(\s*(?:<([^<>]+)>|([^\s()<>]+))(?:\s+"[^"]*")?\s*\)')
UNSUPPORTED = re.compile(
    r"!\[|\]\s*[\[(]|\[\[|^\s*\[[^]]+\]:|<\s*[a-z][^>]*\b(?:src\w*|href|data|style)\s*="
    r"|<\s*(?:img|iframe|embed|object|script|style|video|audio|source|link)\b",
    re.I,
)
LOCAL = re.compile(
    r"file:/{1,3}|(?<![A-Za-z0-9])[a-z]:[\\/]|\\\\[^\\\s]+\\"
    r"|/(?:home|Users|mnt|tmp|var|private|etc|root|Volumes|opt)/|~/|_工作区[/\\]",
    re.I,
)


def target(raw, page):
    url = html.unescape(raw)
    if re.match(r"^(https?://|mailto:)", url, re.I) or url.startswith("#"):
        return None
    try:
        path = unquote(re.split("[?#]", url, 1)[0], errors="strict")
    except UnicodeError:
        raise Problem("无法解析链接编码，请使用 UTF-8 相对路径") from None
    if (not path or path.startswith(("/", "~")) or "_工作区" in path.split("/")
            or re.search(r'[:\\\x00-\x1f%]', path)):
        raise Problem(f"不安全的本地路径 {raw}，请改用公开文件的相对路径")
    return posixpath.normpath(posixpath.join(posixpath.dirname(page), path))


def references(page, text, allowed):
    for n, line in lines(text, page):
        line = INLINE_CODE.sub(" ", line)
        where = f"{page}:{n}"
        for match in LINK.finditer(line):
            try:
                name = target(match[1] or match[2], page)
            except Problem as exc:
                raise Problem(f"{where} {exc}") from None
            if name is None:
                continue
            if name.startswith("资源/"):
                yield name, where
            elif name not in allowed:
                raise Problem(f"{where} {name} 不在本次读本内，请核对章节、索引或公开资源路径")
        rest = LINK.sub("", line)
        if LOCAL.search(rest) or UNSUPPORTED.search(rest):
            raise Problem(f"{where} 发现可疑本机路径或无法安全解析的嵌入，请改用单行相对链接或围栏示例")


def collect(book, rows, cover, include_index):
    pages = {COVER: cover}
    for row in rows:
        text = book.text(row.path)
        if text.split("\n", 1)[0] != "# " + row.title:
            raise Problem(f"{row.path}:1 标题与 README.md:{row.line} 不符，应为 # {row.title}")
        pages[row.path] = text
    if include_index:
        pages[INDEX] = book.text(INDEX)
    resources = {}
    for page, text in pages.items():
        for name, where in references(page, text, pages):
            if name not in resources:
                try:
                    resources[name] = book.read(name)
                except Problem as exc:
                    raise Problem(f"{where} {exc}", exc.code) from None
    return pages, resources


def render(title, rows, rev, preview, index):
    label = "未定稿试读范围" if preview else "阅读范围"
    body = [title, "", f"**{label} · {rev[:12]} · {rows[0].number} 至 {rows[-1].number}**",
            "", "请按目录顺序阅读。反馈时可以引用原句或章末的定位号。", ""]
    if index:
        body.extend([f"[读后索引]({INDEX})", ""])
    body.extend(["## 目录", ""])
    volume = ""
    for row in rows:
        if row.volume != volume:
            volume = row.volume
            if body[-1]:
                body.append("")
            body.extend([volume, ""])
        body.append(f"- [{row.title}]({row.path})")
    return "\n".join(body) + "\n"


def write_copy(out, rows, pages, resources):
    for i, row in enumerate(rows):
        nav = []
        if i:
            nav.append(f"[上一章]({rows[i - 1].number}.md)")
        nav.append("[目录](../README.md)")
        if i + 1 < len(rows):
            nav.append(f"[下一章]({rows[i + 1].number}.md)")
        pages[row.path] = (pages[row.path].rstrip("\n") + "\n\n---\n\n"
                           + " ／ ".join(nav) + f"\n\n反馈定位 {row.number}\n")
    files = {name: text.encode("utf-8") for name, text in pages.items()}
    files.update(resources)
    out.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)


def execute(args, result):
    exporting = args.command == "export"
    if exporting and args.rev == "WORKTREE":
        raise Problem("export 禁止 WORKTREE，请指定书稿提交", 2)
    book = Book(args.book, args.rev)
    result["rev"] = book.rev
    title, cover, rows = contents(book, result["warnings"])
    if exporting:
        out = args.out.expanduser()
        if os.path.lexists(out):
            raise Problem(f"{out} 已存在，请另选仓外新目录", 2)
        out = out.resolve()
        if book.root == out or book.root in out.parents:
            raise Problem("--out 请指定小说仓以外的新目录", 2)
        if not rows:
            raise Problem("README.md 没有可导出的章节，请先登记正文")
        if args.through is not None:
            numbers = [row.number for row in rows]
            if args.through not in numbers:
                raise Problem(f"--through 章号 {args.through} 不在目录，请核对版本", 2)
            end = numbers.index(args.through) + 1
            if args.with_index and end < len(rows):
                raise Problem("--with-index 只能用于全书，请移除该选项或取全书", 2)
            rows = rows[:end]
        cover = render(title, rows, book.rev, args.preview, args.with_index)
    result["chapters"] = [row.number for row in rows]
    include_index = args.with_index if exporting else book.has_index()
    pages, resources = collect(book, rows, cover, include_index)
    if exporting:
        write_copy(out, rows, pages, resources)
        result["out"] = str(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "export"):
        sub = commands.add_parser(name, allow_abbrev=False, help="只读检查" if name == "check" else "导出读本")
        sub.add_argument("--book", type=Path, required=True, help="小说 Git 根目录")
        sub.add_argument("--rev", required=name == "export", default="WORKTREE", help="稿本提交，check 默认 WORKTREE")
        sub.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    sub.add_argument("--out", type=Path, required=True, help="仓外的新目录")
    sub.add_argument("--through", help="按目录取至此章（含）")
    sub.add_argument("--preview", action="store_true", help="标记为未定稿试读")
    sub.add_argument("--with-index", action="store_true", help="附全书读后索引")

    args = parser.parse_args()
    result = dict(ok=False, rev=args.rev, chapters=[], warnings=[], errors=[])
    code = 0
    try:
        execute(args, result)
        result["ok"] = True
    except Problem as exc:
        code = exc.code
        result["errors"].append(str(exc))
    except (OSError, RuntimeError, UnicodeError) as exc:
        code = 3
        result["errors"].append(f"操作失败，请核对路径、编码和权限。{exc}")
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"稿本 {result['rev']}，目录顺序 " + (" → ".join(result["chapters"]) or "无"))
        for warning in result["warnings"]:
            print(f"提醒：{warning}")
        for error in result["errors"]:
            print(f"错误：{error}")
        if not code:
            print(f"读本已导出至 {result['out']}" if "out" in result else "结构检查通过")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
