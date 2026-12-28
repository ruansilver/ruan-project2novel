"""v1.1.1 独立复审的十项用例，以及 v1.1.2 补充回归。仅写临时目录。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(os.environ.get("PROJECT2NOVEL_REPO", Path(__file__).resolve().parents[1])).expanduser().resolve()
NAME = "ruan-project2novel"
CLI = Path(os.environ.get("PROJECT2NOVEL_SCRIPT", ROOT / "src" / NAME / "scripts/project2novel.py")).resolve()
INSTALL = ROOT / "install" / "install.py"
PY = [sys.executable, "-B", "-X", "utf8"]


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for path in [CLI, INSTALL, ROOT / "evals/器材室/rental.py"]:
            if not path.is_file():
                raise FileNotFoundError("请在维护仓根运行，或设置 PROJECT2NOVEL_REPO。缺少 " + str(path))

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="p2n-111-")
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", PYTHONIOENCODING="utf-8")
        self.book = self.tmp / "书稿"

    def cmd(self, *args, extra=None):
        env = self.env.copy()
        env.update(extra or {})
        return subprocess.run([str(x) for x in args], cwd=self.tmp, env=env,
                              encoding="utf-8", capture_output=True, timeout=40)

    def git(self, folder, *args):
        folder.mkdir(exist_ok=True, parents=True)
        r = self.cmd("git", "-C", folder, "-c", "user.name=Review",
                     "-c", "user.email=review@example.invalid", "-c", "core.autocrlf=false",
                     "-c", "commit.gpgsign=false", *args)
        self.assertEqual(r.returncode, 0, r.stderr)

    def commit(self, folder):
        self.git(folder, "add", "--all")
        self.git(folder, "commit", "-m", "review fixture", "-q")

    def make_book(self, front="", body="开门。", volume=""):
        self.git(self.book, "init", "-q")
        put(self.book / "README.md", "# 渡口\n\n## 公开前言\n\n给读者。\n\n" + front +
            "\n\n## 目录\n\n" + volume + "- [第一天](正文/C001.md)\n")
        put(self.book / "正文/C001.md", "# 第一天\n\n" + body + "\n")
        put(self.book / "资源/底图.png", "仅测试文件选择")
        put(self.book / "_工作区/草稿.md", "保留在本地。")
        self.commit(self.book)

    def tool(self, *options, checking=False):
        out = self.tmp / ("读本" + str(len(list(self.tmp.glob("读本*")))))
        args = ["check"] if checking else ["export", "--out", out]
        r = self.cmd(*PY, CLI, *args, "--book", self.book, "--rev", "HEAD", "--json", *options)
        self.assertIn(r.returncode, (0, 1, 2, 3), r.stderr)
        info = json.loads(r.stdout)
        self.assertEqual(info["ok"], r.returncode == 0, info)
        if checking or r.returncode:
            self.assertFalse(out.exists(), "检查或失败不应写出副本")
        return r.returncode, info, out

    def export(self, *options):
        code, info, out = self.tool(*options)
        self.assertEqual(code, 0, info)
        self.assertFalse((out / "_工作区").exists())
        return (out / "README.md").read_text(encoding="utf-8"), out

    def package(self):
        # 教材与版号来自样章设定。用发布版安装器，另建干净的临时仓与标签。
        repo = self.tmp / "教材"
        self.git(repo, "init", "-q")
        script = put(repo / "install/install.py", INSTALL.read_text(encoding="utf-8"))
        pkg = repo / "src" / NAME
        put(pkg / "agents/openai.yaml", "name: demo\n")
        put(pkg / "scripts/project2novel.py", "# 课堂示例\n")
        for version, title in [("2.7.0", "写一次告别。"), ("2.8.0", "写下那人走前最后一句话。")]:
            put(pkg / "SKILL.md", version + "\n[课题](templates/开场.md)\n")
            put(pkg / "templates/开场.md", title + "\n")
            self.commit(repo)
            self.git(repo, "tag", "v" + version)
            if version == "2.7.0":
                shutil.copytree(pkg, self.tmp / "旧教材")
        return script, pkg

    def test_01_unseen_sequence(self):
        # 原样和教学改键各用一个新查询对象。循环内不重建，不重置计数。
        src = (ROOT / "evals/器材室/rental.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("key = room"), 1)
        query = "\nd = Desk()\nfor n in (5, 2, 5, 6, 6):\n    print(d.available('北库', n), d.scans)\n"
        b, w = "('B07',) 1", "('B07', 'W02') 2"
        for text, answer in [(src, [b] * 5), (src.replace("key = room", "key = (room, days)"),
                                              [b, w, "('B07',) 2", "() 3", "() 3"])]:
            r = self.cmd(*PY, put(self.tmp / "试算.py", text + query))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.splitlines(), answer)

    def test_02_seat_nine_with_or_without_local_edit(self):
        script, pkg = self.package()
        for edit in (False, True):
            seat = self.tmp / ("九号改过题" if edit else "九号")
            dest = seat / NAME
            shutil.copytree(self.tmp / "旧教材", dest)
            if edit:
                put(dest / "templates/开场.md", "末班船那天，谁没上船？\n")
            extra = put(dest / "渡口.txt", "那天没上船的是我。")
            args = [*PY, script, "--skills-dir", seat]
            before = files(dest)
            self.assertEqual(self.cmd(*args).returncode, 1)
            self.assertEqual(files(dest), before)
            extra.rename(seat / "渡口.txt")
            baseline = files(dest)
            check = self.cmd(*args, "--check")
            self.assertEqual(check.returncode, 1)
            self.assertEqual(check.stderr.splitlines()[1:], ["内容不同 SKILL.md", "内容不同 templates/开场.md"])
            self.assertEqual(files(dest), baseline)
            self.assertEqual(self.cmd(*args).returncode, int(edit))
            self.assertEqual(files(dest), baseline if edit else files(pkg))
            self.assertEqual((seat / "渡口.txt").read_text(encoding="utf-8"), "那天没上船的是我。")

    def test_03_atx_and_preview_controls(self):
        self.make_book("## 编辑记录\n\n内部文字\n![图](资源/底图.png)")
        for options in [(), ("--preview",), ("--through", "C001")]:
            text, out = self.export(*options)
            self.assertEqual("给读者。" in text, not options)
            self.assertNotIn("内部文字", text)
            self.assertFalse((out / "资源/底图.png").exists())

    def test_04_private_and_generic_paths(self):
        self.make_book(body="通用目录 `/home/`、/tmp/。")
        self.export()
        put(self.book / "正文/C001.md", "# 第一天\n\n`/home/example/note.md`\n")
        self.commit(self.book)
        for mode in (True, False):
            self.assertEqual(self.tool(checking=mode)[0], 1)

    def ensure_boundary(self, heading, first):
        self.make_book(heading + "\n\n内部文字\n![底图](资源/底图.png)")
        for flags in [("--preview",), ("--through", "C001")]:
            text, out = self.export(*flags)
            self.assertNotIn("给读者。", text)
            self.assertNotIn(first, text)
            self.assertNotIn("内部文字", text)
            self.assertFalse((out / "资源/底图.png").exists())
        # 若后续版本对不支持的标题直接报明位置并拒绝导出，也满足此处的隔离要求。
        code, info, out = self.tool()
        if code == 1:
            self.assertIn("README.md", str(info["errors"]))
            return
        self.assertEqual(code, 0, info)
        text = (out / "README.md").read_text(encoding="utf-8")
        self.assertIn("给读者。", text)
        unexpected = [s for s in (first, "内部文字") if s in text]
        if (out / "资源/底图.png").exists():
            unexpected.append("资源/底图.png")
        self.assertEqual(unexpected, [], "正式全书包含了后面一节的内容")

    def test_05_numbered_setext_heading(self):
        # '#12' 中间没有空格。标题靠下一行的短横线形成。
        self.ensure_boundary("#12 编辑记录\n--------", "#12 编辑记录")

    def test_06_multiline_setext_heading(self):
        self.ensure_boundary("备选结局是赶不上船\n编辑记录\n--------", "备选结局是赶不上船")

    def test_07_list_then_separator(self):
        # 列表项紧接分隔线，这一行不属于下划线式标题。
        self.make_book("- 公开条目\n---\n后面仍属前言\n\n## 编辑记录\n内部文字")
        text, _ = self.export()
        self.assertIn("公开条目", text)
        self.assertIn("后面仍属前言", text)
        self.assertNotIn("内部文字", text)

    def test_08_project_relative_paths(self):
        self.make_book(body="先看 `src/views/home/index.vue`，再读 `src/main/java/com/example/home/IndexController.java`。")
        results = [self.tool(checking=mode) for mode in (True, False)]
        self.assertEqual([r[0] for r in results], [0, 0], [r[1]["errors"] for r in results])

    def test_09_volume_validation(self):
        # 卷名来自目录。章节名和书名受检查，卷名也应该在 check 时报告。
        self.make_book(volume="### /home/example/notes\n")
        results = [self.tool(checking=mode) for mode in (True, False)]
        self.assertEqual([r[0] for r in results], [1, 1], [r[1]["errors"] for r in results])

    def test_10_upgrade_uses_own_repository(self):
        script, pkg = self.package()
        other = self.tmp / "无关空仓"
        self.git(other, "init", "-q")
        env = {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
        seat = self.tmp / "七号"
        dest = seat / NAME
        shutil.copytree(self.tmp / "旧教材", dest)
        before = files(dest)
        args = [*PY, script, "--skills-dir", seat]
        inherited = self.cmd(*args, extra=env)
        if inherited.returncode:
            self.assertEqual(files(dest), before)
            self.assertEqual(self.cmd(*args).returncode, 0, "清除外部 Git 变量后应能识别原版")
        self.assertEqual(files(dest), files(pkg))
        self.assertEqual(inherited.returncode, 0, inherited.stderr)


    def test_11_foreign_tag_cannot_authorize_local_edit(self):
        script, _ = self.package()
        seat = self.tmp / "八号"
        dest = seat / NAME
        shutil.copytree(self.tmp / "旧教材", dest)
        put(dest / "templates/开场.md", "自留练习\n")
        before = files(dest)
        other = self.tmp / "另一套教材"
        self.git(other, "init", "-q")
        shutil.copytree(dest, other / "src" / NAME)
        self.commit(other)
        self.git(other, "tag", "v2.7.0")
        inherited = {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
        r = self.cmd(*PY, script, "--skills-dir", seat, extra=inherited)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(files(dest), before)

    def test_12_setext_whole_paragraph_after_separate_blocks(self):
        self.make_book()
        # 引用后的空行明确结束引用，否则接下来的文字仍可能是引用续段。
        for before in ("### 小标题", "> 题记\n", "~~~\n示例\n~~~", "----"):
            with self.subTest(before=before):
                put(self.book / "README.md", "# 书\n## 公开前言\n\n欢迎\n\n" + before +
                    "\n#7 草稿\n  编辑手记\n  末行\n===\n内部\n![图](资源/底图.png)\n"
                    "## 目录\n- [第一天](正文/C001.md)\n")
                self.commit(self.book)
                text, out = self.export()
                self.assertIn(before, text)
                self.assertNotIn("草稿", text)
                self.assertNotIn("编辑手记", text)
                self.assertNotIn("内部", text)
                self.assertFalse((out / "资源/底图.png").exists())

    def test_13_list_continuation_and_thematic_break(self):
        self.make_book("1. 公开一\n   接着说\n---\n公开二\n\n* 项目\n---\n"
                       "公开三\n\n> 旁注\n---\n公开四\n## 只给作者\n秘密")
        text, _ = self.export()
        for phrase in ("公开一", "接着说", "公开二", "公开三", "公开四"):
            self.assertIn(phrase, text)
        self.assertNotIn("秘密", text)

    def test_14_relative_segments_and_absolute_paths(self):
        self.make_book(body="模块/home/views 与 ../src/tmp/io，见 [src/mnt/a](C001.md) 或 "
                       "`lib/Users/names.py`，也可查看 https://example.org/home/start。")
        self.assertEqual(self.tool(checking=True)[0], 0)
        self.export()
        for path in ("`/Users/alice/t`", "位置（/home/alice/稿）", "[/etc/例](C001.md)",
                     "目录=/root/例", "引用&#47; 工作区 /tmp/notes.txt", "file:///var/log"):
            with self.subTest(path=path):
                put(self.book / "正文/C001.md", "# 第一天\n" + path + "\n")
                self.commit(self.book)
                for mode in (True, False):
                    self.assertEqual(self.tool(checking=mode)[0], 1)

    def test_15_cover_diagnostics_use_source_lines(self):
        self.make_book()
        for line in ("### /home/example/notes", "- [/home/example/notes](正文/C001.md)"):
            with self.subTest(line=line):
                last = "\n- [第一天](正文/C001.md)" if line.startswith("#") else ""
                put(self.book / "README.md", "# 书\n前言\n\n## 目录\n" + line + last + "\n")
                self.commit(self.book)
                for mode in (True, False):
                    code, info, _ = self.tool(checking=mode)
                    self.assertEqual(code, 1)
                    self.assertIn("README.md:5", str(info["errors"]))

    def test_16_ordered_text_does_not_split_a_heading(self):
        # 数字 2 不能在普通段落中间开启有序列表。
        self.ensure_boundary("两种底稿\n2. 备用结局\n===", "两种底稿")

    def test_17_unspecified_continuation_is_not_silently_cut(self):
        self.make_book("- 公开条目\n未缩进的续行\n---\n仍需公开\n## 编辑\n内部")
        for checking in (True, False):
            code, info, _ = self.tool(checking=checking)
            self.assertEqual(code, 1)
            self.assertIn("README.md:9", str(info["errors"]))
        text, _ = self.export("--preview")
        self.assertNotIn("公开条目", text)

    def test_18_bad_preface_reference_points_at_author_source(self):
        self.make_book("![图](资源/不存在.png)")
        for checking in (True, False):
            code, info, _ = self.tool(checking=checking)
            self.assertEqual(code, 1)
            self.assertIn("README.md:7", str(info["errors"]))
        self.export("--through", "C001")


if __name__ == "__main__":
    unittest.main()
