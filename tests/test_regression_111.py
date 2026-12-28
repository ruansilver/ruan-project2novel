# -*- coding: utf-8 -*-
"""原审查的 11 项用例和 v1.1.1 回归。只创建临时 Git 仓，支持 Python 3.8+。
在维护仓根运行 python3 -B -X utf8 -m unittest discover -s tests -v。
设置 PROJECT2NOVEL_SCRIPT 可单独复验临时安装的脚本。
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def find_script():
    # 兼容独立运行、放入 tests/、从运行包根执行三种场景。
    if os.getenv("PROJECT2NOVEL_SCRIPT"):
        return Path(os.environ["PROJECT2NOVEL_SCRIPT"]).expanduser().resolve()
    for base in (Path(__file__).resolve().parent.parent, Path.cwd()):
        for child in ("src/ruan-project2novel/scripts/project2novel.py",
                      "scripts/project2novel.py"):
            if (base / child).is_file():
                return (base / child).resolve()
    raise RuntimeError("请在维护仓根运行，或设置 PROJECT2NOVEL_SCRIPT 指向待测脚本。")


def put(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


class DesignReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = find_script()
        if not cls.script.is_file():
            raise FileNotFoundError(str(cls.script))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="project2novel-review-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.book = self.folder / "甲书"
        self.out = self.folder / "试读 本"
        # 清理继承自宿主的 Git 变量，只有专门检查选仓的用例才额外传 GIT_DIR。
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_TERMINAL_PROMPT="0")

    def git(self, book, *args):
        cmd = ["git", "-C", str(book), "-c", "user.name=Review",
               "-c", "user.email=review@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.check_output(cmd + list(args), env=self.env).decode("utf-8").strip()

    def make_book(self, body, book=None):
        # 两本书故意使用相同章号。错取另一本书时，目录和标题也可以完全合法。
        book = book or self.book
        put(book / "README.md", "# " + book.name + "\n\n## 目录\n\n"
            "- [开场](正文/C001.md)\n- [结尾](正文/C002.md)\n")
        put(book / "正文/C001.md", "# 开场\n\n" + book.name + "\n\n" + body + "\n")
        put(book / "正文/C002.md", "# 结尾\n\n后文\n")
        put(book / "_工作区/备忘.md", "作者留存的测试文字\n")
        # 这些是虚构字节。我们只检查文件选择，不评价图像内容。
        put(book / "资源/图.png", b"figure")
        put(book / "资源/备用.png", b"unused")
        self.git(book, "init", "-q")
        self.git(book, "add", "--", "README.md", "正文", "_工作区", "资源")
        self.git(book, "commit", "-qm", "fixture")
        return self.git(book, "rev-parse", "HEAD")

    def call(self, mode, extra=None):
        cmd = [sys.executable, "-B", "-X", "utf8", str(self.script), mode,
               "--book", str(self.book), "--rev", "HEAD", "--json"]
        if mode == "export":
            cmd += ["--preview", "--through", "C001", "--out", str(self.out)]
        env = self.env.copy()
        env.update(extra or {})
        result = subprocess.run(cmd, cwd=self.folder, env=env, capture_output=True,
                                encoding="utf-8", timeout=30)
        self.assertIn(result.returncode, (0, 1, 2, 3), result.stderr)
        obj = json.loads(result.stdout)
        self.assertEqual(obj["ok"], result.returncode == 0, obj)
        self.assertEqual(bool(obj["errors"]), result.returncode != 0, obj)
        return result.returncode, obj

    def rejected(self, mode):
        code, obj = self.call(mode)
        self.assertEqual(code, 1, (mode, "应报告书稿内容错误", obj))
        self.assertIn("C001.md", str(obj["errors"]), obj)
        self.assertFalse(self.out.exists(), "失败时不应写出读本")

    def assert_correct_book(self, mode):
        correct = self.make_book("这是甲书。")
        other = self.folder / "乙书"
        self.make_book("这是乙书。", other)
        code, obj = self.call(mode, {"GIT_DIR": str(other / ".git")})
        # 可以明确拒绝定位冲突，也可以在隔离环境中只读取 --book 指定的仓库。
        if code:
            self.assertIn(code, (2, 3), obj)
            self.assertFalse(self.out.exists())
            return
        self.assertEqual(obj["rev"], correct, "目标是甲书，却使用了另一个仓库的提交")
        if mode == "export":
            text = (self.out / "正文/C001.md").read_text(encoding="utf-8")
            self.assertIn("这是甲书。", text)
            self.assertNotIn("这是乙书。", text)

    def test_01_normal_image_and_excluded_files(self):
        self.make_book("![图](../资源/图.png)")
        code, obj = self.call("export")
        self.assertEqual(code, 0, obj)
        actual = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(actual, {"README.md", "正文/C001.md", "资源/图.png"})

    def test_02_plain_fenced_example(self):
        self.make_book("~~~md\n![图](../资源/备用.png)\n~~~")
        code, obj = self.call("export")
        self.assertEqual(code, 0, obj)
        self.assertFalse((self.out / "资源/备用.png").exists())

    def test_03_plain_private_link(self):
        self.make_book("[内部备忘](../_工作区/备忘.md)")
        self.rejected("check")
        self.rejected("export")

    def test_04_check_respects_book(self):
        self.assert_correct_book("check")

    def test_05_export_respects_book(self):
        self.assert_correct_book("export")

    def test_06_list_picture(self):
        # 列表中空行后的四空格仍可能是正文。支持则必须带图，未支持则明确拒绝。
        self.make_book("- 看这张图\n\n    ![图](../资源/图.png)")
        code, obj = self.call("export")
        if code == 0:
            self.assertTrue((self.out / "资源/图.png").is_file(), "导出成功但读本缺图")
        else:
            self.assertEqual(code, 1, obj)
            self.assertIn("C001.md", str(obj["errors"]))
            self.assertFalse(self.out.exists())

    def test_07_check_list_private_link(self):
        self.make_book("- 一条说明\n\n    [内部备忘](../_工作区/备忘.md)")
        self.rejected("check")

    def test_08_export_list_private_link(self):
        self.make_book("- 一条说明\n\n    [内部备忘](../_工作区/备忘.md)")
        self.rejected("export")

    def test_09_list_unselected_chapter(self):
        # 全书里 C002 合法。仅导出 C001 时不可把通往未选章的链接带出去。
        self.make_book("- 接下来\n\n    [后文](C002.md)")
        self.rejected("export")

    def test_10_quoted_fenced_example(self):
        # 引用块中的围栏代码是示意文字，不应额外导出实际文件。
        self.make_book("> ~~~md\n> ![仅作示意](../资源/备用.png)\n> ~~~")
        code, obj = self.call("export")
        if code == 0:
            self.assertFalse((self.out / "资源/备用.png").exists(), "按代码示例复制了多余资源")
        else:
            self.assertEqual(code, 1, obj)
            self.assertIn("C001.md", str(obj["errors"]))
            self.assertFalse(self.out.exists())

    def test_11_local_path_in_link_title(self):
        # 用虚构路径验证导出文字。链接指向公开图，但鼠标悬停提示仍会显示本机路径。
        self.make_book('[图](../资源/图.png "/home/sample/草稿.md")')
        self.rejected("export")

    def new_commit(self, changes):
        for path, content in changes.items():
            put(self.book / path, content)
        self.git(self.book, "add", "--", *changes)
        self.git(self.book, "commit", "-qm", "update fixture")

    def full(self, *options, code=0):
        # 显式另选目录。验证失败时，连空目录也不应创建。
        dest = self.folder / ("读本-" + str(len(list(self.folder.iterdir()))))
        args = [sys.executable, "-B", "-X", "utf8", str(self.script), "export",
                "--book", str(self.book), "--rev", "HEAD", "--out", str(dest), "--json"]
        result = subprocess.run([*args, *options], env=self.env, cwd=self.folder, timeout=30,
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["ok"], code == 0)
        self.assertEqual(dest.exists(), code == 0)
        return dest

    def test_12_last_real_directory_and_bom(self):
        self.make_book("正文")
        self.new_commit({"README.md": "\ufeff# 甲书\r\n## 目录\n旧的例子\n~~~\n## 目录\n~~~\n"
                         "## 目录\n- [开场](正文/C001.md)\n- [结尾](正文/C002.md)\n",
                         "正文/C001.md": "\ufeff# 开场\r\n保留正文中的\ufeff符号。\n",
                         "读后索引.md": "\ufeff# 索引\n"})
        self.assertEqual(self.call("check")[0], 0)
        dest = self.full("--with-index")
        self.assertTrue((dest / "正文/C001.md").read_bytes().startswith("# 开场\n保留正文中的\ufeff".encode()))
        self.assertTrue((dest / "读后索引.md").read_bytes().startswith(b"# "))

    def test_13_local_text_and_inline_code(self):
        self.make_book("可介绍 /tmp/、/etc/、/var/ 和 `/opt/`。参看[文档](https://example.org/home/docs)。")
        self.assertEqual(self.call("check")[0], 0)
        self.full()
        for body in [r"`C:\Users\Example\草稿.txt`", "`/home/example/note`",
                     "![图 /home/test/notes](../资源/图.png)", "[/mnt/d/test](https://example.org)",
                     '![图](../资源/图.png "/tmp/secret")', "`[示例](file:///private/test)`"]:
            with self.subTest(body=body):
                self.new_commit({"正文/C001.md": "# 开场\n" + body + "\n"})
                self.rejected("check")
                self.rejected("export")

    def test_14_public_preface_scope_and_assets(self):
        self.make_book("一段文字")
        cover = ("# 书\n前情提要只留在仓内\n~~~\n## 公开前言\n示例内容\n~~~\n"
                 "## 公开前言\n给读者的话\n![配图](资源/图.png)\n"
                 "## 内部札记\n不应出现\n## 目录\n- [开场](正文/C001.md)\n- [结尾](正文/C002.md)\n")
        self.new_commit({"README.md": cover})
        for args in [(), ("--preview",), ("--through", "C001"), ("--through", "C002")]:
            with self.subTest(options=args):
                out = self.full(*args)
                text = (out / "README.md").read_text(encoding="utf-8")
                for phrase in ("前情提要只留在仓内", "示例内容", "不应出现"):
                    self.assertNotIn(phrase, text)
                self.assertEqual("给读者的话" in text, not args)
                self.assertEqual((out / "资源/图.png").exists(), not args)
        self.new_commit({"README.md": cover.replace("资源/图.png", "_工作区/备忘.md")})
        self.full(code=1)
        self.full("--preview")
        self.new_commit({"README.md": cover.replace("## 内部札记", "## 公开前言")})
        self.full(code=1)
        self.assertEqual(self.call("check")[0], 1)

    def test_15_list_content_and_quoted_examples(self):
        self.make_book("1. 说明\n\n    ![图](../资源/图.png)\n\n"
                       "> > ```md\n> > ![例](../资源/备用.png)\n> > ```\n\n"
                       "- 项目\n\n    ~~~md\n    ![例](../资源/备用.png)\n    ~~~\n")
        out = self.full()
        self.assertTrue((out / "资源/图.png").exists())
        self.assertFalse((out / "资源/备用.png").exists())
        self.new_commit({"正文/C001.md": "# 开场\n> ~~~md\n> 示例\n![图](../资源/图.png)\n"})
        self.rejected("check")
        self.rejected("export")

    def test_16_worktree_bom_and_existing_prose(self):
        self.make_book("合法正文")
        path = self.book / "README.md"
        cover = "\ufeff" + path.read_text(encoding="utf-8").replace("## 目录", "普通前言\n## 目录")
        self.new_commit({"README.md": cover})
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(self.script),
                                "check", "--book", str(self.book), "--json"],
                                env=self.env, cwd=self.folder, timeout=30, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(path.read_text(encoding="utf-8"), cover)
        self.assertNotIn("普通前言", (self.full() / "README.md").read_text(encoding="utf-8"))

    def test_17_list_resumes_after_quotation(self):
        self.make_book("- 第一项\n\n  > 换一条建议\n\n    [内部](../_工作区/备忘.md)")
        self.rejected("check")
        self.rejected("export")

    def test_18_quoted_example_in_list(self):
        self.make_book("1. 试读\n\n    > ~~~md\n    > ![例](../资源/备用.png)\n    > ~~~"
                       "\n\n    ![实图](../资源/图.png)")
        out = self.full()
        self.assertTrue((out / "资源/图.png").is_file())
        self.assertFalse((out / "资源/备用.png").exists())

    def test_19_preface_ends_before_underlined_heading(self):
        self.make_book("正文")
        for marker in ("====", "----"):
            with self.subTest(marker=marker):
                self.new_commit({"README.md": "# 书\n\n## 公开前言\n给读者\n\n"
                                 f"编辑意见\n{marker}\n不要透露结局\n![图](资源/备用.png)\n"
                                 "## 目录\n- [开场](正文/C001.md)\n- [结尾](正文/C002.md)\n"})
                out = self.full()
                text = (out / "README.md").read_text(encoding="utf-8")
                self.assertIn("给读者", text)
                self.assertNotIn("编辑意见", text)
                self.assertNotIn("不要透露结局", text)
                self.assertFalse((out / "资源/备用.png").exists())

    def test_20_directory_names_are_not_private_filenames(self):
        self.make_book("可以讨论通用目录 `/home/`、/tmp/、/Users/。")
        self.assertEqual(self.call("check")[0], 0)
        self.full()
        self.new_commit({"正文/C001.md": "# 开场\n[记录 /Users/test/private.md](C001.md)\n"})
        self.rejected("export")

    def test_21_separator_after_example_keeps_preface(self):
        self.make_book("正文")
        self.new_commit({"README.md": "# 书\n## 公开前言\n~~~\n## 示例标题\n~~~\n---\n还在前言\n"
                         "# 工作笔记\n作者复核\n## 目录\n- [开场](正文/C001.md)\n"})
        cover = (self.full() / "README.md").read_text(encoding="utf-8")
        self.assertIn("还在前言", cover)
        self.assertNotIn("作者复核", cover)


if __name__ == "__main__":
    unittest.main()
