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
    # 从钩子或另一仓库启动时，定位变量可优先于 -C。只清理子进程，
    # 不改调用者环境。工作树、引用、对象和索引都交给目标仓自行解析。
    env = dict(os.environ, LC_ALL="C")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                 "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                 "GIT_NAMESPACE", "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE"):
        env.pop(name, None)
    run = subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(root),
         "-c", "core.warnAmbiguousRefs=true", *args],
        capture_output=True, env=env,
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
            return self.read(name).decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeDecodeError:
            raise Problem(f"{name} 请保存为 UTF-8") from None


QUOTE = re.compile(r"^ {0,3}> ?")
BULLET = re.compile(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)])( +|$)")
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+|$)")
UNDERLINE = re.compile(r" {0,3}(?:=+|-+)[ \t]*")
SEPARATOR = re.compile(r" {0,3}([*_-])(?:[ \t]*\1){2,}[ \t]*")


def lines(text, page):
    """跳过代码块，保留行号、原文以及是否位于列表或引用内。"""
    fence = None
    parents = []  # 按嵌套顺序记下每层的列表缩进或引用符
    can_indent = True
    for number, raw in enumerate(text.split("\n"), 1):
        line = raw.expandtabs(4)
        for i, prefix in enumerate(parents):
            if prefix == ">":
                quote = QUOTE.match(line)
                if quote:
                    line = line[quote.end():]
                    continue
            elif not line.strip() or line.startswith(prefix):
                line = line[len(prefix):]
                continue
            if fence:
                raise Problem(f"{page}:{fence[1]} 列表或引用内的代码围栏未闭合，请检查缩进")
            del parents[i:]
            can_indent = True
            break

        if fence:
            marker = fence[0]
            end = FENCE.match(line)
            if end and end[1][0] == marker[0] and len(end[1]) >= len(marker) and not end[2].strip():
                fence = None
                can_indent = True
            continue

        # 例如列表标记“- ”占两列。下一段四格缩进只剩两格，仍应查链接。
        while True:
            quote = QUOTE.match(line)
            bullet = BULLET.match(line)
            if quote:
                parents.append(">")
                line = line[quote.end():]
            elif bullet:
                # 普通段落中只有从 1 开始的有序列表能打断段落。
                marker = line[:bullet.start(1)].strip()
                if not can_indent and marker[0].isdigit() and int(marker[:-1]) != 1:
                    break
                padding = len(bullet[1])
                width = bullet.start(1) + (padding if 1 <= padding <= 4 else 1)
                parents.append(" " * width)
                line = line[width:]
            else:
                break
            can_indent = True
        if can_indent and line.startswith("    "):
            continue
        match = FENCE.match(line)
        if match and not (match[1][0] == "`" and "`" in match[2]):
            fence = (match[1], number)
            continue
        can_indent = not line.strip() or bool(HEADING.match(line) or SEPARATOR.fullmatch(line))
        yield number, raw, bool(parents)
    if fence:
        raise Problem(f"{page}:{fence[1]} 代码围栏未闭合，请补齐结束标记")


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
    check_visible(title, f"{COVER}:1")
    # 前言可以讨论“目录”本身。只有围栏外的最后一个独立标题定义阅读顺序。
    start = max((n for n, line, _ in lines(text, COVER) if line == "## 目录"), default=None)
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
            check_visible(line, f"{COVER}:{n}")
            volume = line
            continue
        match = ENTRY.fullmatch(line)
        if not match or not plain(match[1]):
            raise Problem(f"README.md:{n} 目录只允许空行、### 卷名或 - [纯文本章名](正文/C001.md)，请检查章路径")
        name, path = match.groups()
        check_visible(name, f"{COVER}:{n}")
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
# 绝对路径从词首开始。src/views/home/index.vue 中的 home 属于项目目录。
LOCAL = re.compile(
    r"file:/{1,3}|(?<![A-Za-z0-9])[a-z]:[\\/]|\\\\[^\\\s]+\\"
    r"|~/|_工作区[/\\]|(?<![\w./+-])/(?:home|Users|mnt|private|root|Volumes|tmp|var|etc|opt)/"
    r"(?=[^\s`，。、：；！？）》”’\])},;])",
    re.I,
)


def check_visible(text, where):
    if LOCAL.search(html.unescape(text)):
        raise Problem(f"{where} 发现疑似本机或工作区路径，请改用公开相对路径或脱敏示例")


def public_preface(cover, include):
    """返回公开前言和原文行偏移。下划线属于它上面连续的整个普通段落。"""
    start = end = paragraph = None
    previous = 0
    after_container = False
    for n, line, nested in lines(cover, COVER):
        if line == "## 公开前言":
            if start is not None:
                raise Problem(f"{COVER}:{n} 公开前言重复，请只保留一处")
            start = n - 1
            continue
        if not include or start is None or end is not None:
            continue
        if n != previous + 1:  # 中间跳过了代码块
            paragraph = None
            after_container = False
        previous = n
        heading = HEADING.match(line)
        if heading and not nested and len(heading[1]) <= 2:
            end = n - 1
        elif paragraph is not None and UNDERLINE.fullmatch(line):
            if after_container:
                raise Problem(f"{COVER}:{n} 列表或引用续段和标题边界不清，请缩进续段或改用独立的 ## 标题")
            end = paragraph
        elif not line.strip() or heading or SEPARATOR.fullmatch(line):
            paragraph = None
            after_container = False
        elif nested:
            paragraph = None
            after_container = True
        elif paragraph is None:
            paragraph = n - 1
    if not include or start is None:
        return "", 0
    return "\n".join(cover.split("\n")[start:end]).rstrip("\n"), start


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


def references(page, text, allowed, offset=0):
    for n, line, _ in lines(text, page):
        where = f"{page}:{n + offset}"
        # 只掩去另有 target() 校验的目的地，保留标签、图片说明和悬停标题。
        # 行内代码也会出现在实际读本中，所以先核对可见路径，再跳过示例链接。
        def visible(match):
            part = 1 if match[1] else 2
            start, end = match.span(part)
            return line[match.start():start] + " " + line[end:match.end()]

        visible_text = LINK.sub(visible, line)
        # 行内代码中的“链接”只是文字，目的地同样可见。
        inline = " ".join(m[0] for m in INLINE_CODE.finditer(line))
        check_visible(visible_text + " " + inline, where)
        line = INLINE_CODE.sub(" ", line)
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
        if UNSUPPORTED.search(rest):
            raise Problem(f"{where} 发现可疑本机路径或无法安全解析的嵌入，请改用单行相对链接或围栏示例")


def collect(book, rows, cover, include_index, cover_offset=0):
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
        for name, where in references(page, text, pages, cover_offset if page == COVER else 0):
            if name not in resources:
                try:
                    resources[name] = book.read(name)
                except Problem as exc:
                    raise Problem(f"{where} {exc}", exc.code) from None
    return pages, resources


def render(title, rows, rev, preview, index, preface):
    label = "未定稿试读范围" if preview else "阅读范围"
    body = [title, "", f"**{label} · {rev[:12]} · {rows[0].number} 至 {rows[-1].number}**",
            "", "请按目录顺序阅读。反馈时可以引用原句或章末的定位号。", ""]
    if preface:
        body.extend([preface, ""])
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
    include_preface = not exporting or (not args.preview and args.through is None)
    preface, offset = public_preface(cover, include_preface)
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
        # 书名、卷名与章名已按原目录检查。只读取本次会交付的前言及其资源。
        cover = preface
    result["chapters"] = [row.number for row in rows]
    include_index = args.with_index if exporting else book.has_index()
    pages, resources = collect(book, rows, cover, include_index, offset if exporting else 0)
    if exporting:
        pages[COVER] = render(title, rows, book.rev, args.preview, args.with_index, cover)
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
