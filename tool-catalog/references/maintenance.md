# 维护与验证

使用 Python 3.10 以上版本，只有标准库。下例沿用主文件的 `$catalog`。带空格的路径和中文短语整体加引号。`--data` 写在子命令前，`--json` 写在子命令后。独立测试用空的临时数据目录，不会引入默认技能路径。

## 收录和纠错

```powershell
python -I -B -X utf8 $catalog register photo-index --name '图片清点' --path '实际脚本路径' --tags '图片,清点,分辨率' --aliases '图片有多大,按尺寸分组' --purpose '统计本地图片尺寸分布' --category '图像' --project '项目名' --state '需适配' --note '检查输入目录与输出覆盖'
python -I -B -X utf8 $catalog register photo-index --path '迁移后实际路径'
python -I -B -X utf8 $catalog register photo-index --state '可复用' --proof '验证日期、样本范围和结果'
python -I -B -X utf8 $catalog learn photo-index '清点图片大小,按像素整理'
python -I -B -X utf8 $catalog search '按像素整理' --limit 3
python -I -B -X utf8 $catalog show photo-index --all
python -I -B -X utf8 $catalog check
```

- 编号使用小写英文、数字、点、短横或下划线。`register` 按编号更新，未传的字段保留，显式传入的列表替换旧值。自动发现后可用同一路径和新编号补录，或直接更新自动编号。`--via` 记录会话中的能力名，和 `--path` 二选一。`--related` 是逗号分隔的已有编号。当前环境有插件时核对实际工具清单，不从缓存猜测启用状态。
- 每条记录写动作、领域、产物、限制和口语别名，避免只写名称。同类工具分别记录强项和不适用场景。`learn` 追加已确认的短别名，避免输入原对话。漏用复盘可用同一查询比较前后结果。只有确认停用才用 `retire 编号`。再次 `register` 并给出有效状态可以恢复。
- 自动发现的条目默认“待核验”。能在适用范围内直接复用写“可复用”，需换输入、改路径或调整工程写“需适配”，仅借鉴方法写“仅参考”。用 `--proof` 记录实际验证范围。入口文件的修改时间或大小变化会提示复核，确认后再用 `--proof` 更新。主入口为目录时只判断存在，不证明其内部文件齐全。
- `check` 检查主入口与来源，不执行脚本。遇变更、受限或缺失返回非零。`show --all` 可列全配套文件，使用前独立核实。`list --pending` 查看新候选。`sync` 可单独刷新。

## 自动发现的范围

```powershell
python -I -B -X utf8 $catalog source tools '选定的工具目录' --project '项目名' --category '图像' --tags '图片,批量'
python -I -B -X utf8 $catalog source project '项目根目录'
python -I -B -X utf8 $catalog source skills '技能根目录'
```

每次检索、登记和检查均刷新已登记来源。无需常驻服务。普通安装首次收录本机已有的用户技能根。首次查询识别到当前项目标志时会加入该项目。给出 `--data` 的隔离环境只通过 `init` 或 `source` 指定范围。新增工具在任务中直接登记，其他程序放进指定目录的工具在下次刷新出现。新增未覆盖的工具目录时主动添加准确来源。不要登记整个个人目录、系统盘、依赖目录或缓存目录。

| 来源 | 发现范围 |
|---|---|
| skills | 直接子目录的 SKILL.md 名称与简短描述 |
| flat | 直接文件中的工具后缀 |
| tools | 当前目录及一层子目录的常见脚本、程序和子目录技能 |
| project | 根目录常用脚本与程序，常见 tools、scripts、bin、工具、脚本等目录，及常用技能目录 |
| workspace | 每个直接子项目按 project 处理 |

通用规则跳过隐藏目录、依赖、若干敏感名称及链接。只把可信、具体、允许清点的目录加入来源。后缀与目录规则并不覆盖任意软件安装。发现过程只读技能文件头部与文件元数据，不读普通脚本正文，不启动工具。全局及项目限制始终生效。

## 数据边界

默认私有位置为 `$CODEX_HOME/tool-catalog`，未设置时为 `~/.codex/tool-catalog`。`registry.json` 是本机主表，含学习结果、类别及有限回退历史。`registry.previous.json` 是上次变动前的副本，`catalog.md` 是派生目录。写入使用进程锁与原子替换。损坏时先保留原件并检查备份，避免拿空表覆盖。不要将这些文件、客户素材、日志、个人路径或原始查询写回通用代码和示例。分类个性化及回退使用[自适应说明](adaptive.md)中的命令，不用替换整张表。
