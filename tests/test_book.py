import json

from support import Case, SCRIPT, commit, files, git, put, snapshot


COVER = """# 晚班车

```markdown
## 目录
- [例](正文/C099.md)
```

后卷导读，不应进入读本。

## 目录

### 第一卷
- [候车](正文/C001.md)
- [插队](正文/C003.md)

### 第二卷
- [终点](正文/C002.md)
"""
ONE = """# 候车

![站牌](../资源/站%20牌.png)
[往后看](C003.md#插队)

~~~~md
![假图](../资源/不存在.png)
[示例](../_工作区/答案.md)
~~~~
"""


class BookTests(Case):
    def setUp(self):
        super().setUp()
        self.book = self.tmp / "样例 一本书" / "小说"
        self.out = self.tmp / "导出 A"
        put(self.book, "README.md", COVER)
        put(self.book, "正文/C001.md", ONE)
        put(self.book, "正文/C003.md", "# 插队\n补入的前提。\n")
        put(self.book, "正文/C002.md", "# 终点\n旧稿\n")
        put(self.book, "资源/站 牌.png", b"\x89PNG\r\n\x1a\nfixture")
        put(self.book, "资源/备用.png", b"unused")
        put(self.book, "_工作区/答案.md", "秘密")
        git(self.book, "init", "-q")
        self.rev = commit(self.book)

    def command(self, command, *args, code=0, book=None):
        run = self.python(SCRIPT, command, "--book", book or self.book, *args, "--json", code=code)
        result = json.loads(run.stdout)
        self.assertEqual(run.stderr, "")
        self.assertLessEqual({"ok", "rev", "chapters", "warnings", "errors"}, result.keys())
        self.assertEqual((result["ok"], bool(result["errors"])), (not code, bool(code)))
        return result

    def export(self, *args, rev="HEAD", out=None, code=0):
        return self.command("export", "--out", out or self.out, "--rev", rev, *args, code=code)

    def test_check_diagnoses_without_writing(self):
        for path, broken, clue in [
            ("正文/C003.md", None, "正文/C003.md"),
            ("README.md", COVER + "- [重号](正文/C001.md)\n", "C001"),
            ("正文/C002.md", "# 另一个标题", "正文/C002.md:1"),
            ("README.md", COVER.replace("正文/C003", "正文/C3"), "README.md:"),
            ("README.md", COVER + "## 附录", "README.md:"),
            ("README.md", COVER.replace("[候车]", "[*候车*]"), "README.md:"),
            ("README.md", "# 书\n前言", "目录"),
            ("README.md", COVER + "```\n例子\n```", "目录"),
            ("正文/C001.md", b"\xff", "UTF-8"),
        ]:
            with self.subTest(path=path, clue=clue):
                orig = (self.book / path).read_bytes()
                if broken is None:
                    (self.book / path).unlink()
                else:
                    put(self.book, path, broken)
                before = snapshot(self.book)
                result = self.command("check", code=1)
                self.assertIn(clue, str(result["errors"]))
                self.assertEqual(snapshot(self.book), before)
                put(self.book, path, orig)
        put(self.book, "正文/C004.md", "# 游离\n")
        before = snapshot(self.book)
        result = self.command("check")
        self.assertIn("C004", str(result["warnings"]))
        self.assertEqual(result["chapters"], ["C001", "C003", "C002"])
        self.assertEqual(result["rev"], "WORKTREE")
        self.assertEqual(snapshot(self.book), before)
        (self.book / "正文/C004.md").unlink()
        self.assertFalse(self.command("check")["warnings"])

    def test_empty_and_unsectioned(self):
        put(self.book, "README.md", "# 书\n\n## 目录\n")
        self.assertIn("为空", str(self.command("check")["warnings"]))
        commit(self.book)
        self.export(code=1)
        self.assertFalse(self.out.exists())
        put(self.book, "README.md", "# 书\n## 目录\n- [终点](正文/C002.md)\n")
        self.assertEqual(self.command("check")["chapters"], ["C002"])

    def test_m_isolated_prefix_and_full(self):
        git(self.book, "tag", "manuscript", self.rev)
        put(self.book, "正文/C002.md", "# 终点\n新稿\n")
        commit(self.book)
        put(self.book, "README.md", "# 工作树的草稿\n")
        git(self.book, "add", "--", "README.md")
        (self.book / "资源/站 牌.png").unlink()
        put(self.book, "正文/C001.md", "# 改过的标题\n")
        put(self.book, "私人.md", "请勿摄取")
        before = snapshot(self.book)
        self.assertEqual(self.command("check", "--rev", "manuscript")["rev"], self.rev)
        result = self.export("--through", "C003", "--preview", rev=self.rev)
        self.assertEqual(result["rev"], self.rev)
        self.assertEqual(result["out"], str(self.out))
        self.assertEqual(result["chapters"], ["C001", "C003"])
        data = files(self.out)
        self.assertEqual(set(data), {"README.md", "正文/C001.md", "正文/C003.md", "资源/站 牌.png"})
        self.assertTrue(data["资源/站 牌.png"].startswith(b"\x89PNG"))
        cover = data["README.md"].decode()
        self.assertIn("未定稿试读范围", cover)
        self.assertIn(self.rev[:12], cover)
        self.assertLess(cover.index("[候车]"), cover.index("[插队]"))
        for forbidden in ["第二卷", "后卷导读", "C002", "秘密", "C099"]:
            self.assertNotIn(forbidden, cover)
        first, last = [data[f"正文/{name}.md"].decode() for name in ("C001", "C003")]
        self.assertNotIn("上一章", first)
        self.assertIn("[下一章](C003.md)", first)
        self.assertIn("[目录](../README.md)", first)
        self.assertIn("[上一章](C001.md)", last)
        self.assertNotIn("下一章", last)
        self.assertIn("反馈定位 C003", last)
        self.export(rev=self.rev, code=2)
        self.assertEqual(files(self.out), data)
        full = self.tmp / "全部"
        self.export(rev="manuscript", out=full)
        self.assertIn("旧稿", (full / "正文/C002.md").read_text(encoding="utf-8"))
        self.assertIn("[下一章](C002.md)", (full / "正文/C003.md").read_text(encoding="utf-8"))
        self.assertEqual(before, snapshot(self.book))

    def test_unsafe_and_missing_references(self):
        for link in [
            "[答案](../_工作区/答案.md)", "![图片](../资源/无.png)", "[跳出](../../README.md)",
            "[未登记](C555.md)", "[拒绝](../%5F工作区/答案.md)", "[盘](D:/x.txt)",
            "[家](file:///private/notes)", '<img src="../_工作区/答案.md">',
            "![嵌入][图]", "![没有目标]", "![[../秘密]]", "[断开](../资源/未完整", "/home/name/draft",
            "[图](../资源/../../README.md)", "![图片](../资源/%2E%2E/_工作区/x)",
        ]:
            with self.subTest(link=link):
                put(self.book, "正文/C003.md", "# 插队\n" + link)
                commit(self.book)
                before = snapshot(self.book)
                for result in (self.command("check", code=1), self.export(code=1)):
                    self.assertIn("正文/C003.md:2", result["errors"][0])
                self.assertFalse(self.out.exists())
                self.assertEqual(snapshot(self.book), before)

    def test_only_requested_chapters_and_closed_links(self):
        self.export("--through", "C001", code=1)  # C001 引用了 C003
        put(self.book, "正文/C002.md", "# 终点\n[后文](../_工作区/后文.md)")
        put(self.book, "正文/C004.md", "# 游离\n")
        commit(self.book)
        self.export(code=1)
        result = self.export("--through", "C003")
        self.assertIn("C004", str(result["warnings"]))
        self.assertNotIn("正文/C004.md", files(self.out))

    def test_index_and_references(self):
        self.export("--with-index", code=1)
        put(self.book, "读后索引.md", "[终点](正文/C002.md) ![补图](资源/备用.png)\n")
        commit(self.book)
        self.export("--with-index", "--through", "C003", code=2)
        self.export("--with-index", "--through", "C002")
        self.assertIn("读后索引.md", files(self.out))
        self.assertIn("资源/备用.png", files(self.out))
        self.out = self.tmp / "默认"
        put(self.book, "读后索引.md", "[私有](_工作区/答案.md)")
        commit(self.book)
        self.command("check", code=1)
        self.export("--with-index", code=1)
        self.export()
        self.assertNotIn("读后索引.md", files(self.out))

    def test_usage_errors_and_git_failure(self):
        self.command("check", book=self.book / "正文", code=2)
        self.export("--through", "C404", code=2)
        self.export(rev="WORKTREE", code=2)
        self.export(out=self.book / "新目录", code=2)
        self.export(rev="not-a-revision", code=3)
        self.python(SCRIPT, "export", "--book", self.book, "--out", self.out, code=2)
        self.assertFalse(self.out.exists())

    def test_examples_do_not_pull_in_resources(self):
        put(self.book, "正文/C003.md", "# 插队\n行内示例 `![旧图](../资源/备用.png)`\n"
            "\n    ![旧图](../资源/备用.png)\n\n[网页](https://example.org)\n")
        commit(self.book)
        self.export()
        self.assertNotIn("资源/备用.png", files(self.out))

    def test_no_ambiguous_revision_or_broken_navigation(self):
        git(self.book, "branch", "draft", self.rev)
        put(self.book, "正文/C003.md", "# 插队\n```python\nprint(1)\n")
        git(self.book, "tag", "draft", commit(self.book))
        self.export(rev="draft", code=3)
        self.export(rev="refs/tags/draft", code=1)
        self.assertFalse(self.out.exists())
        self.export(rev="refs/heads/draft")

    def test_reject_symlinks(self):
        try:
            (self.book / "资源/链接.png").symlink_to("../_工作区/答案.md")
        except OSError as exc:
            self.skipTest(str(exc))
        put(self.book, "正文/C003.md", "# 插队\n![图](../资源/链接.png)")
        commit(self.book)
        self.command("check", code=1)
        self.export(code=1)
        self.assertFalse(self.out.exists())
