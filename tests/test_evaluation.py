"""确定性对照。只在临时根运行，资料集成可通过 RUAN_DEVDOCS 指定本机脚本。"""

import json
import os
from pathlib import Path
import shutil

from support import Case, INSTALL, NAME, ROOT, commit, files, git, put, snapshot


EVAL = ROOT / "evals"
SOURCE = (EVAL / "器材室/rental.py").read_text(encoding="utf-8")


class Evaluation(Case):
    def test_record_visits_with_and_without_cache(self):
        # 在夹具里观察实际遍历，保留对三次/六次读取的断言。正文可以换变量或删去打印实验。
        put(self.tmp, "rental.py", SOURCE)
        put(self.tmp, "count.py", """from rental import Desk

class LoggedStock(list):
    def __iter__(self):
        for item in super().__iter__():
            print("读到", item[0])
            yield item

for clear in (False, True):
    d = Desk()
    d.stock["北库"] = LoggedStock(d.stock["北库"])
    for _ in range(2):
        if clear:
            d.cache.clear()
        print(d.available("北库", 2), d.scans)
""")
        scanned = "读到 B07\n读到 W02\n读到 R09\n"
        one = "('B07', 'W02') 1\n"
        two = "('B07', 'W02') 2\n"
        self.assertEqual(self.python("count.py").stdout, scanned + one + one + scanned + one + scanned + two)

    def test_rental_counts(self):
        first = "7 () 1\n2 () 1\n" + "2 ('B07', 'W02') 1\n" + "7 ('B07', 'W02') 1\n" * 2
        second = "7 () 1\n2 ('B07', 'W02') 2\n2 ('B07', 'W02') 1\n" + "7 () 2\n" * 2
        for name, text, expected in [
            ("A", SOURCE, first),
            ("B", SOURCE.replace("key = room", "key = (room, days)"), second),
        ]:
            folder = self.tmp / name
            put(folder, "rental.py", text)
            shutil.copyfile(EVAL / "器材室/run.py", folder / "run.py")
            self.assertEqual(self.python("run.py", cwd=folder).stdout, expected)

    def test_revised_story_experiments(self):
        # 每组新建一个对象，组内保持同一份缓存。读者看到的现象和作者的换条件题分开核实。
        self.assertEqual(SOURCE.count("key = room"), 1)
        revised = SOURCE.replace("key = room", "key = (room, days)")
        pair = ("B07", "W02")
        all_codes = pair + ("R09",)
        for text, days, expected in [
            (SOURCE, (2, 5, 6), [(pair, 1)] * 3),
            (SOURCE, (6, 2, 6), [((), 1)] * 3),
            (revised, (6, 2, 6), [((), 1), (pair, 2), ((), 2)]),
            (SOURCE, (5, 1), [(("B07",), 1)] * 2),
            (SOURCE, (1,), [(all_codes, 1)]),
            (revised, (5, 1, 1), [(("B07",), 1), (all_codes, 2), (all_codes, 2)]),
            (revised, (2, 5, 6, 6), [(pair, 1), (("B07",), 2), ((), 3), ((), 3)]),
        ]:
            with self.subTest(days=days):
                put(self.tmp, "rental.py", text)
                put(self.tmp, "query.py", f"""from rental import Desk
d = Desk()
print([(d.available("北库", n), d.scans) for n in {days!r}])
""")
                self.assertEqual(self.python("query.py").stdout.strip(), repr(expected))

    def check_sample(self, source):
        book = self.tmp / "一份新稿"
        shutil.copytree(EVAL / source, book)
        git(book, "init", "-q")
        rev = commit(book)
        dest = self.tmp / "试读本"
        self.python(INSTALL, "--skills-dir", self.tmp / "Skills")
        script = self.tmp / "Skills" / NAME / "scripts/project2novel.py"
        self.python(script, "check", "--book", book, "--rev", rev)
        self.python(script, "export", "--preview", "--book", book, "--rev", rev, "--out", dest)
        self.assertEqual({p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()},
                         {"README.md", "正文/C001.md"})
        self.assertIn((book / "正文/C001.md").read_text(encoding="utf-8").strip(),
                      (dest / "正文/C001.md").read_text(encoding="utf-8"))

    def test_sample_export(self):
        self.check_sample("小说")

    def test_revised_sample_export(self):
        self.check_sample("1.1.1/小说")

    def test_new_story_export(self):
        self.check_sample("1.1.1/渡口写作班")

    def test_112_equipment_export(self):
        self.check_sample("1.1.2/小说")

    def test_112_workshop_export(self):
        self.check_sample("1.1.2/渡口写作班")

    def test_inventory_changes_do_not_invalidate_either_cache(self):
        for key in ("room", "(room, days)"):
            with self.subTest(key=key):
                put(self.tmp, "rental.py", SOURCE.replace("key = room", "key = " + key))
                put(self.tmp, "query.py", """from rental import Desk
d = Desk()
print(d.available("北库", 2), d.scans)
d.stock["北库"].remove(("W02", 2))
print(d.available("北库", 2), d.scans)
""")
                self.assertEqual(self.python("query.py").stdout, "('B07', 'W02') 1\n" * 2)

    def test_workshop_update(self):
        # 教材、标签、机号均为夹具，调用实际安装器。区别检查差异与允许覆盖。
        repo = self.tmp / "教材"
        src = repo / "src" / NAME
        installer = put(repo, "install/install.py", INSTALL.read_bytes())
        git(repo, "init", "-q")
        git(repo, "config", "core.autocrlf", "false")
        put(src, "agents/openai.yaml", "name: workshop\n")
        put(src, "scripts/project2novel.py", "# 教材\n")

        def package(version, question):
            put(src, "SKILL.md", f"版本 {version}\n[开场](templates/开场.md)\n")
            put(src, "templates/开场.md", question + "\n")
            git(repo, "tag", "v" + version, commit(repo))

        def run(seat, *options, code=0, script=installer):
            before = files(seat)
            result = self.python(script, "--skills-dir", seat, *options, code=code)
            if options or code:
                self.assertEqual(files(seat), before)
            else:
                self.assertEqual(files(seat / NAME), files(src))
            return result.stderr.splitlines()[1:]

        package("2.7.0", "写一次告别。")
        seats = [self.tmp / str(i) for i in range(7, 12)]
        for seat in seats:
            run(seat)
        seven, eight, nine, ten, eleven = seats
        put(eight / NAME, "templates/开场.md", "末班船那天，谁没上船？\n")
        extra = put(nine / NAME, "渡口.txt", "那天没上船的是我。")
        put(ten / NAME, "templates/开场.md", "写一次告别。 \n")
        beside = put(eleven, "渡口.txt", extra.read_bytes())
        package("2.8.0", "写下那人走前最后一句话。")
        changed = ["内容不同 SKILL.md", "内容不同 templates/开场.md"]
        for seat in (seven, eight, ten, eleven):
            self.assertEqual(run(seat, "--check", code=1), changed)
        self.assertIn("额外文件 渡口.txt", run(nine, "--check", code=1))
        run(seven)
        for seat in (eight, nine, ten):
            run(seat, code=1)
        extra.rename(nine / "渡口.txt")
        self.assertEqual(run(nine, "--check", code=1), changed)
        run(nine)
        # 另一临时仓仅有新版标签，未触碰任何已有标签。
        short = self.tmp / "只有新版"
        shutil.copytree(repo, short, ignore=shutil.ignore_patterns(".git"))
        git(short, "init", "-q")
        git(short, "tag", "v2.8.0", commit(short))
        run(eleven, code=1, script=short / "install/install.py")
        run(eleven)
        self.assertEqual(beside.read_bytes(), (nine / "渡口.txt").read_bytes())

    def test_devdocs_archive_roundtrip(self):
        script = Path(os.getenv("RUAN_DEVDOCS", str(
            Path.home() / ".agents/skills/ruan-dev-skills/scripts/devdocs.py")))
        if not script.is_file():
            self.skipTest("指定 RUAN_DEVDOCS 可联测本机资料工具")
        script = script.resolve()
        self.python(INSTALL, "--skills-dir", self.tmp / "Skills")
        skill = self.tmp / "Skills" / NAME
        e = self.tmp / "作品 E"
        b, r = e / "小说", e / "AI dev docs"
        v = r / "trial-7"
        a = self.tmp / "来源"
        put(a, "rental.py", SOURCE)
        git(a, "init", "-q")
        baseline = commit(a)
        put(b, "README.md", "# 放学铃\n\n## 目录\n")
        put(b, "_工作区/创作.md", f"规则版本：ruan-project2novel 1.1.2\n\n"
            f"## 书与来源\n相对小说仓 ../../来源，A {baseline}。读者会 Python。\n\n"
            "## 主线与人物\n学生要定拍摄日。\n\n## 覆盖与学习\n判断能否复用一次查询。\n\n"
            "## 写作约定\n无附加要求。\n\n## 待办与审读\n待试写。\n")
        git(b, "init", "-q")
        origin = commit(b)
        original = snapshot(a), snapshot(b)

        # 小型实填输入，模拟反馈插在探索和连载之间。归档实跑，编排与实际生效不在这里模拟成成功。
        explore = e / "需求包-探索-器材"
        put(explore, "00-任务说明.md",
            f"读者会 Python。只读相对小说仓 ../../来源 的 A {baseline}，仅允许在临时副本做对照。"
            f"交付仓为小说，起点 {origin}，资料版本 trial-7。"
            "先读本包 规则/references/作品仓与接力.md，再读取证与选材。按长篇与教学写一场定拍摄日的选择。"
            "读者要能沿 Desk.available 判断哪次查询真的少筛一次。交走查、样段、未证处后等校准。")
        put(explore, "02-步骤拆分要求.md",
            "初始化只写资料。S001 的 W 为无，记录原始 HEAD、现场和验证入口。"
            "后续据本包任务、取证规则与有效约定，只许改小说创作页、首章和目录。"
            "换查询顺序核计数，运行归档工具 check，样段交付即止。缺证保留原目标并回写。")
        for folder in ("references", "templates", "scripts"):
            shutil.copytree(skill / folder, explore / "规则" / folder)
        amend = e / "需求包-修改-节奏"
        put(amend, "00-修改说明.md",
            f"原话「以后能算的先让我猜」。针对小说 {origin} 的后续推演，尚无旧章需回改。"
            "增量补充探索要求，不取代原有目标。先核指针与半成品。接入后在授权步更新约定，"
            "在首次比较两次调用的正文中核实读者先有判断机会。")
        serial = e / "需求包-连载-上卷"
        put(serial, "00-任务说明.md",
            "测试输入，假设已认可借用场景。增量写上卷首次查询，保留探索的来源与规则、修改包的节奏要求。"
            "按本轮索引回查探索包 规则/references/ 长篇与教学、试读与修改。交第一章试读即止。")
        put(serial, "01-规划方案.md",
            "上卷从定日子到核实可借条件，下卷待定。近期先问两次，读者先推演是否复用，"
            "再揭晓次数。人物不能据名单保证预订。")
        put(serial, "02-步骤拆分要求.md",
            "依索引核实探索规则、节奏要求与现场。W 限小说的章文、目录和创作页，T 验小说。"
            "复算同一对象的两次查询，check 后导出试读。留原答，回修后复验。缺证保留未验并回写。")

        def docs(command, *args):
            return json.loads(self.python(script, command, "--root", r, *args).stdout)

        probe = ("--version-dir", v, "--source", explore, "--code", b)
        self.assertEqual(docs("check-root", *probe)["state"], "no-repo")
        repo = docs("check-root", *probe, "--init")["repos"]["main"]
        self.assertEqual((v / repo["rel"]).resolve(), b)
        self.assertEqual(repo["head"], origin)
        v.mkdir()
        plans = []
        for source, label in ((explore, "探索"), (amend, "修改"), (serial, "连载")):
            batch = docs("archive", "--version-dir", v, "--source", source, "--label", label)
            plan = r / batch["dir"]
            self.assertEqual(plan.parent, v / "plans")
            self.assertTrue(plan.name.startswith(batch["pid"] + "-"))
            plans.append((batch, source, plan))
            commit(r)
        self.assertEqual(len({item[0]["pid"] for item in plans}), 3)
        for batch, source, plan in plans:
            verified = docs("verify", "--plan-dir", plan)
            self.assertEqual(verified["manifest_entries"], batch["files"])
            self.assertTrue(docs("same", "--plan-dir", plan, "--source", source)["same"])
            self.assertEqual((plan / source.name / next(source.glob("00-*.md")).name).read_bytes(),
                             next(source.glob("00-*.md")).read_bytes())
            if os.getenv("RUAN_EVIDENCE"):
                print(batch, verified, "same=true", "rel=" + repo["rel"])
        rules = plans[0][2] / explore.name / "规则"
        self.assertTrue((rules / "references/长篇与教学.md").is_file())
        self.python(rules / "scripts/project2novel.py", "check", "--book", b, "--rev", origin)
        self.assertEqual(original, (snapshot(a), snapshot(b)))
