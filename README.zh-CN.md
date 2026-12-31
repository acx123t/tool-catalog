# Tool Catalog · 跨项目工具目录

[English](README.md) · **简体中文**

**只记得以前做过什么，也能让 AI 找回当时的工具。** Tool Catalog 是一个 Codex Skill，也可以作为本地 Python 命令行工具独立使用。下次 AI 准备重写脚本或安装软件时，先查一遍你已有的工具。

> “上次交稿前，我们是不是写过一个检查整批图片尺寸的脚本？帮我找出来。这次只看尺寸，别改原图。”

旧项目里可能有两个脚本，一个统计图片尺寸，一个批量缩图。只要登记过它们的用途，你在新项目里说出这句话，助手就能找出前者，告诉你它在哪个项目、从哪里运行、为什么适用。先看结果，再决定是否执行。

| 你遇到的问题 | 目录能帮你做什么 |
|---|---|
| 换了对话或项目，AI 又从头写一遍。 | 集中检索过去的脚本、命令行工具、Skill、模型工程和插件入口，原文件留在原处。 |
| 记得用途，想不起名称，每次说法还不一样。 | 按任务、标签、别名或项目查找，支持常用中英文近义词。 |
| 同样说“预览”，做印刷和做视频时想用的工具不同。 | 根据各项目的实际使用结果微调排序。明确点名时，工具名和完整别名优先。 |
| 旧工具换了位置，或者只能在原项目里运行。 | 核对主入口，标出文件变化、适用条件和需要复核的地方。 |

**Python 3.10+ · 仅用标准库 · 无需常驻服务 · 目录脚本不联网**

## 在 Codex 中开始使用

[下载源码 ZIP](https://github.com/acx123t/tool-catalog/archive/refs/heads/main.zip) 并解压，或克隆仓库。将里面的 [`tool-catalog/`](tool-catalog/) 文件夹复制到用户技能目录。默认安装位置为 `~/.codex/skills/tool-catalog/`。如果设置了 `CODEX_HOME`，就放到它下面的 `skills` 目录。已有同名安装时，先核对本地改动。

在你想整理的项目里新开一个 Codex 对话，试着这样说。

> 用 $tool-catalog 盘点这个项目，按实际用途给工具分类。找找有没有检查图片尺寸的工具，告诉我来源、运行入口和使用限制。先不要运行找到的脚本。

在其他项目重复这个步骤，就能共用一份本机目录。你也可以一次指定几个允许清点的项目文件夹。

如果希望 AI 今后主动检索，可以在个人 `AGENTS.md` 中加入下面这段。

```text
安装工具或重写可能已有的脚本前，先用 $tool-catalog 按需求检索。
新增可复用工具时主动登记，迁移时更新入口。首次使用或提示待整理时，
根据我的项目建立和复查大类。每个任务中，同一工具只记录一次已核实
的最终结果。回退后尊重暂停学习的状态。
```

助手负责理解任务和提出分类方案。目录脚本负责发现文件、匹配候选、保存调整。命令支持 `--json`，方便其他能运行本地脚本的助手读取结果。

## 不安装也能试

在仓库根目录打开 PowerShell，运行下面的示例。它只会在系统临时目录里创建独立的测试目录和一个空脚本，不会清点你的个人项目。

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ("catalog-" + [guid]::NewGuid())
$tools = New-Item -ItemType Directory -Path "$demo/archive/tools"
$cli = "./tool-catalog/scripts/catalog.py"

python -I -B -X utf8 $cli --data "$demo/local" source tools $tools.FullName --project "图片归档" --tags "图片尺寸"
New-Item -ItemType File -Path "$tools/image_dimensions.py" | Out-Null
python -I -B -X utf8 $cli --data "$demo/local" search "检查图片尺寸" --json
```

最后一条命令会找到“图片归档”项目里的 `image_dimensions`。这个文件是在**登记文件夹之后**才创建的，下次查询时目录会自动发现它。状态显示为“待核验”，说明找到了入口，还没有执行过这个脚本。

## 用得越久，目录怎么维护

- **发现新工具。** 每次查询都会刷新已登记的目录，默认最多返回 5 项。用 `show <编号>` 查看入口、限制和关联工具。非常规位置的工具以及会话插件可以单独登记。使用插件前仍需核实当前会话是否可用。
- **补上遗漏。** 如果你习惯说“交稿前查尺寸”，可以用 `learn <编号> "交稿前查尺寸"` 把这句话登记成别名。刚发现的脚本信息较少，补充具体用途和常用说法尤其有用。
- **根据结果调整。** 助手通过 `feedback` 记录核实过的使用结果。反复搜索不会增加权重。每积累 3 条结果自动复查，用户明确纠正时立即处理。排序综合调整幅度限制在上下 12% 以内。
- **查看并回退。** 用 `search --explain` 查看排序依据，`search --neutral` 对照关闭偏好后的结果，`audit` 预览调整。用 `history` 查看历史，`rollback` 恢复分类和权重，后来登记的工具和别名仍会保留。回退后暂停学习，直到运行 `resume`。

[查看登记与维护说明](tool-catalog/references/maintenance.md) · [查看分类、反馈与回退说明](tool-catalog/references/adaptive.md)

## 本机数据与隐私

工具路径、别名、使用反馈和最近 24 个历史版本保存在 `$CODEX_HOME/tool-catalog` 或 `~/.codex/tool-catalog`。需要独立目录时，在子命令前加 `--data` 指定位置。请把这些个人数据留在 Git 仓库之外。

自动发现只查看文件名、文件元数据和 Skill 的简短头部。目录脚本不会翻查聊天记录、保存原始检索问题、安装软件或运行找到的工具。调用它的 AI 助手能看到自己请求的结果，详情里可能包含本地路径。请只选择你愿意让该助手查看的目录。

## 测试与设计参考

在仓库根目录运行离线测试。

```sh
python -I -B -X utf8 -m unittest discover -s tests -v
```

本地工具复用参考了 [agent-tool-registry](https://github.com/1dream1436/agent-tool-registry) 和 [ToolScout](https://github.com/licat233/toolscout)，按需求检索参考了 [agentic-skill-router](https://github.com/legendtkl/agentic-skill-router) 和 [skill-router-registry](https://github.com/HPSummer/skill-router-registry)，按需读取和来源管理参考了 [Skill Drawer](https://github.com/omid511/skill-drawer) 和 [Craft](https://github.com/wdx9413/craft)。
