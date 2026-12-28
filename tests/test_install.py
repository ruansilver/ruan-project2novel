import re
import shutil

from support import Case, INSTALL, NAME, ROOT, SOURCE, commit, files, git, put


class InstallTests(Case):
    def setUp(self):
        super().setUp()
        self.parent = self.tmp / "工具 Skills"
        self.target = self.parent / NAME

    def install(self, *args, installer=INSTALL, code=0):
        return self.python(installer, "--skills-dir", self.parent, *args, code=code)

    def test_install_idempotence_conflict_and_isolation(self):
        result = self.install("--check", code=1)
        self.assertIn("SKILL.md", result.stderr)
        self.assertFalse(self.parent.exists())
        other = put(self.parent, "其他技能/资料", "原样保留")
        self.install()
        self.assertEqual({k: v for k, v in files(SOURCE).items() if "__pycache__/" not in k}, files(self.target))
        paths = list(self.target.rglob("*"))
        before = [p.stat().st_mtime_ns for p in paths]
        self.install()
        self.install("--check")
        self.assertEqual(before, [p.stat().st_mtime_ns for p in paths])
        script = self.target / "scripts/project2novel.py"
        book = self.tmp / "小说"
        put(book, "README.md", "# 小书\n## 目录\n")
        git(book, "init", "-q")
        self.assertIn("目录为空", self.python(script, "check", "--book", book).stdout)
        self.python(INSTALL, "--skills-dir", ROOT / "src", code=1)
        put(self.target, "SKILL.md", "本地编辑")
        edits = files(self.target)
        for args in [("--check",), ()]:
            self.assertIn("SKILL.md", self.install(*args, code=1).stderr)
            self.assertEqual(edits, files(self.target))
        self.assertEqual(other.read_text(encoding="utf-8"), "原样保留")

    def test_upgrade_from_recognized_tag_and_no_untracked_changes(self):
        root = self.tmp / "开发仓"
        installer = root / "install/install.py"
        put(root, "install/install.py", INSTALL.read_bytes())
        source = root / "src" / NAME
        shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
        git(root, "init", "-q")
        git(root, "config", "core.autocrlf", "false")
        git(root, "tag", "v1.0.0", commit(root))
        put(source, "scripts/__pycache__/generated.pyc", b"cache")
        self.install(installer=installer)
        self.assertFalse((self.target / "scripts/__pycache__").exists())
        (source / "scripts/__pycache__/generated.pyc").unlink()
        put(source, "templates/单元.md", "模拟下一版模板\n")
        self.assertIn("单元.md", self.install("--check", installer=installer, code=1).stderr)
        local = put(self.target, "额外资料.txt", "保留我")
        self.assertIn("额外资料.txt", self.install(installer=installer, code=1).stderr)
        self.assertTrue(local.exists())
        local.unlink()
        self.install(installer=installer)
        self.assertEqual(files(source), files(self.target))
        self.install("--check", installer=installer)

    def test_reject_target_link(self):
        other = self.tmp / "别的技能"
        other.mkdir()
        self.parent.mkdir()
        try:
            self.target.symlink_to(other, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.install(code=1)
        self.assertEqual(files(other), {})

    def test_portable_references_and_metadata(self):
        self.install()
        entry = (self.target / "SKILL.md").read_text(encoding="utf-8")
        targets = set(re.findall(r"\]\(([^)]+)\)", entry))
        self.assertEqual(targets, set(files(self.target)) - {"SKILL.md", "agents/openai.yaml"})
        for page in self.target.rglob("*.md"):
            text = page.read_text(encoding="utf-8")
            for label in re.findall(r"(?<![!`])\[[^\]]*\]\(([^)]+)\)", text):
                if (label.startswith(("../templates/", "templates/", "references/", "scripts/"))
                        or (page.parent.name == "references" and "/" not in label)):
                    path = (page.parent / label).resolve()
                    self.assertTrue(path.is_file(), (page, label))
                    self.assertIn(self.target, path.parents)
        version = re.search(r'(?m)^  version: "([^"]+)"$', entry)[1]
        design = (ROOT / "design" / "versions" / (version + ".md")).read_text(encoding="utf-8")
        self.assertIn(f'version: "{version}"\nstatus: approved', design)
        for page in [*self.target.glob("references/*.md"), self.target / "templates/小说/_工作区/创作.md",
                     self.target / "templates/探索/00-任务说明.md"]:
            self.assertIn(version, page.read_text(encoding="utf-8"))
        metadata = (self.target / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn(f"${NAME}", metadata)
