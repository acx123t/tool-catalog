# Tool Catalog

**English** · [简体中文](README.zh-CN.md)

Find tools you already built, even when you forget their names. Tool Catalog is a Codex skill and a local Python CLI that lets an AI assistant search across projects before it writes another script or installs another tool.

> “We checked a whole folder of images before the last launch. Can you find that script? I only want the dimensions. Leave the originals alone.”

Suppose an old photo project has two scripts. One reports dimensions. The other resizes images. If you have cataloged what each one does, the assistant can find the checker from a new project, show where it lives and explain why it fits. You can inspect the match before running anything.

| What gets in the way | What the catalog gives you |
|---|---|
| A new chat has no context about last month's work. | A local index of scripts, CLI tools, skills, model projects and plugin references, with their original entry points. |
| You remember the task but call it something different each time. | Search by purpose, tag, alias or project, with common English and Chinese synonyms. |
| Two tools look equally useful for “preview”. | Project preferences can favor the right one. Exact names and aliases keep priority. |
| A script moved, changed or only worked in one project. | A path check, reuse notes and an explicit review status. |

**Python 3.10+ · Standard library only · No background service · No network calls from the catalog**

## Get started with Codex

[Download the source ZIP](https://github.com/acx123t/tool-catalog/archive/refs/heads/main.zip) or clone this repository. Copy the inner [`tool-catalog/`](tool-catalog/) folder into your user skills directory. The default destination is `~/.codex/skills/tool-catalog/`. If you set `CODEX_HOME`, use its `skills` directory. Compare an existing installation before replacing it.

In a fresh Codex session, open a project you want to index and try this prompt.

> Use $tool-catalog to inventory this project. Group tools by the jobs they do. Find anything that checks image dimensions. Show the source project, entry point and limitations. Don't run the candidates.

Run that first step in each project you want to include. The projects share one local catalog. You can also ask the assistant to index several selected folders at once.

For automatic use across projects, add this to your personal `AGENTS.md`.

```text
Before installing a tool or rewriting a utility, search $tool-catalog by task.
Register new reusable tools and update moved entries. On first use or when
review is due, organize categories around my projects. Record one verified
outcome per task and tool. Respect paused learning.
```

The assistant interprets your request and proposes categories. The CLI discovers files, ranks matches and saves confirmed changes. The skill instructions and status messages are currently in Chinese. Use `--json` for structured output.

## Try it without installing

From the repository root, run this PowerShell example. It creates an isolated catalog and an empty placeholder script in a temporary folder. No personal projects are indexed.

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ("catalog-" + [guid]::NewGuid())
$tools = New-Item -ItemType Directory -Path "$demo/archive/tools"
$cli = "./tool-catalog/scripts/catalog.py"

python -I -B -X utf8 $cli --data "$demo/local" source tools $tools.FullName --project "Photo archive"
New-Item -ItemType File -Path "$tools/image_dimensions.py" | Out-Null
python -I -B -X utf8 $cli --data "$demo/local" search "image dimensions" --json
```

The last command finds `image_dimensions` in `Photo archive`, even though the file appeared **after** the folder was registered. Its state is `待核验` (needs review). The catalog has found the file and has never executed it.

## How the catalog stays useful

- **Discovery.** Each lookup refreshes registered folders and returns up to five matches by default. Use `show <id>` for the entry point, notes and related tools. Register unusual paths and session-only capabilities explicitly. For plugins, check availability in the current session.
- **Corrections.** If a useful tool was missed, add a short phrase with `learn <id> "check image sizes"`. Newly discovered scripts initially have little metadata. Descriptive tags and aliases help most here.
- **Feedback.** The assistant records verified outcomes with `feedback`. Searches alone never increase a tool's rank. The catalog reviews every three results and handles explicit corrections immediately. Ranking adjustments are capped at 12% in either direction.
- **Control.** Compare `search --explain` with `search --neutral`. Preview proposed changes with `audit`. Use `history` and `rollback` to restore categories and weights while keeping newer tool registrations and aliases. Learning pauses until `resume`.

[Discovery and registration guide (中文)](tool-catalog/references/maintenance.md) · [Feedback and rollback guide (中文)](tool-catalog/references/adaptive.md)

## What stays local

The CLI stores paths, aliases, usage feedback and up to 24 prior versions of your preferences in `$CODEX_HOME/tool-catalog` or `~/.codex/tool-catalog`. Use `--data` before the subcommand to keep a separate catalog. Keep this directory out of Git.

Discovery uses filenames, file metadata and short skill headers. It does not mine chat history, store raw search queries, install software or execute discovered tools. An assistant can see the results it requests, including local paths in detailed views. Select only folders you are comfortable sharing with that assistant.

## Tests and design references

Run the offline suite from the repository root.

```sh
python -I -B -X utf8 -m unittest discover -s tests -v
```

The design draws on [agent-tool-registry](https://github.com/1dream1436/agent-tool-registry) and [ToolScout](https://github.com/licat233/toolscout) for local tool reuse, [agentic-skill-router](https://github.com/legendtkl/agentic-skill-router) and [skill-router-registry](https://github.com/HPSummer/skill-router-registry) for routing, and [Skill Drawer](https://github.com/omid511/skill-drawer) and [Craft](https://github.com/wdx9413/craft) for loading details on demand and tracking sources.
