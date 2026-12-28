# ruan-project2novel 维护约定

先核实 Git 根、分支、索引、工作树和未跟踪项目，再读目标设计与[问题说明](design/ruan-project2novel-设计解决的问题.md)。本仓长期只维护一个 Skill。开发本工具、替用户写书和被学习的项目是三个独立现场。

## 版本和来源

- `design/versions/X.Y.Z.md` 按 frontmatter 的版本与状态管理。按三段数字取最高的 `approved`，核对文件名。提案先标 `draft`，保留已批准历史。配套依据变化时保留旧版可追溯性。实际结果另记在 `reports/X.Y.Z.md`。正式交付用 `vX.Y.Z` 标签定位。
- [src/ruan-project2novel/](src/ruan-project2novel/) 是唯一运行源码。入口只管触发、约定和路由。场景规则、可填模板和确定性工具按需加载。改动时核对版本、英文标识、界面提示、相对链接和归档副本能否自用。禁止依赖维护仓、旧笔记 Skill 或绝对安装路径。
- 安装器只从源码同步，不做 dist。若更改包结构，同步核对入口资源、安装白名单、旧标签升级及接力包。脚本保持 Python 3.8+ 标准库和 Git。工具仅检查结构与取稿范围，教学与文学质量用实读复核。
- 改动接力边界先核对本机 `ruan-dev-skills` 的入口、协议、固定提示词和脚本接口。尊重已建作品的历史协议。禁止为通过测试修改同级仓、全局安装、真实作品或业务项目。

## 复验

新建或大改时使用本机 `skill-creator`。在本仓根运行以下命令。校验器另需 PyYAML。路径不同时按实际安装调整，Windows 用 `python -X utf8`。

```bash
C="${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-creator/scripts"
python3 -B -X utf8 "$C/quick_validate.py" src/ruan-project2novel
python3 -X utf8 -m unittest discover -s tests -v
T="$(mktemp -d)"
python3 -X utf8 install/install.py --skills-dir "$T/Skills"
python3 -X utf8 install/install.py --skills-dir "$T/Skills" --check
python3 -B -X utf8 "$C/quick_validate.py" "$T/Skills/ruan-project2novel"
```

- [评测说明](evals/README.md) 规定给作者、读者和核对者各看什么。资料脚本可用 `RUAN_DEVDOCS` 指定，缺失时联测跳过，报告明确写出。检查失败现场、索引与提交均受保护。用临时安装跑真实脚本，复装并验证冲突。不要把结构测试算成试读。
- 按当前设计验收，保留可复现输入、最小样文、修改理由、命令、真实观察和未验证范围。独立读者拿不到判据和工作区。报告分开记实跑、模拟、失败与修复。
- 提交前核对 `git status --short --untracked-files=all`、`git diff --cached --check`、`git diff --cached` 与 `git ls-files`，显式暂存归属明确的路径。原始讨论放 `design/history/<版本>/` 仅本地保留。不要提交私人材料、凭据、安装副本或临时产物。尊重用户改动。提交按 `feat: …`、`fix: …`、`test: …`、`chore: …` 等分组。
- 发布按当次授权。先核远端历史与同名标签，不改写历史，不强推。推送后按对象 ID 核对远端分支和标签。正式使用的安装与更新见 [README](README.md)。
