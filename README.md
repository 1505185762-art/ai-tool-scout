# ai-tool-scout

**收藏了很多 AI 视频却没时间看？把多个链接化成一份精简知识导图、重要评论、资源清单与下一步建议。** 支持 B站、抖音、小红书、YouTube 的可用授权证据。

**Low-token video & AI-tool research Agent Skill.** Summarize evidence, surface useful comments, deduplicate resources across videos, and turn them into an actionable report.

[![MIT License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) · [SKILL.md](SKILL.md) · [Offline demo](examples/README.md)

## 60 秒上手 / Quick start

支持 [skills CLI](https://www.skills.sh/docs) 的环境（需兼容的 Node.js / Agent Skills 客户端），先查看 Skill，再按需安装到项目：

```bash
npx skills add 1505185762-art/ai-tool-scout --skill ai-tool-scout
```

也可以手动将本仓库安装到客户端的 Skill 目录。安装后按客户端支持的方式调用，例如在 Codex：

```text
$ai-tool-scout 分析这几个视频与重要评论，合并重复知识，
给出工具官网、下载链接、简明导图和最值得试用的工具。
```

English example: `$ai-tool-scout Compare these video links, deduplicate repeated resources, cite the useful comments, and suggest the next action.`

## 工作流 / Workflow

```mermaid
flowchart LR
    A[多个视频或图文] --> B[已授权可用证据]
    B --> C[精简重点评论]
    C --> D[合并重复资源]
    D --> E[核实链接及评价]
    E --> F[简明导图和行动建议]
```

- 优先最重要的评论，过滤重复与无价值内容；不伪造未看到的评论和字幕。
- 同一项目的多个链接合并，保留不同视频的出处；同名不同项目不误合并。
- 资源评价、视频推荐、有效评论按证据权重整理，AI 补充判断；GitHub Stars 单列。
- 可选离线 HTML 报告；不把本地压缩字符数量当成真实 Token 节省率。

| 平台 | 能力与限制 |
| --- | --- |
| B站 | 有限公开数据、字幕和评论样本；访问受限时停止或正常授权浏览器 |
| 抖音、小红书 | 授权浏览器可见内容导入；不承诺自动全量抓取 |
| YouTube | 授权可见证据或已有公开元数据工具；未取得证据明确标缺 |

## 实际离线演示 / Offline demo

[两个合成视频证据 → 合并去重 → 一份结果](examples/README.md)，包括可运行输入样例及生成的 [HTML 报告](examples/demo.html)。合成数据仅为演示，不代表真实视频、评论或评价。演示无需登录、网络采集或付费模型。

```bash
python -B scripts/quick_scout.py self-test
python -B scripts/video_pipeline.py self-test
```

核心脚本使用 Python 3.10+ 标准库；可选 MCP 需要额外安装 `mcp`。无本地工具能力的 AI 可以阅读说明与精简证据，但不能凭空获取外部视频。遇访问限制使用正常授权方式，不绕过；仅处理有权使用的内容。详见 [轻量操作](references/quick-workflow.md) 和 [平台适配](references/video-platforms.md)。

## 另一个 Skill

调研完工具，想直接把想法做成软件？试试 [software-builder](https://github.com/1505185762-art/software-builder)。

欢迎 [报告可复现的问题或建议](https://github.com/1505185762-art/ai-tool-scout/issues/new)，请不要附带登录凭证、私人链接或聊天原文。觉得有帮助可以 Star，方便以后找到。

采用 [MIT](LICENSE)。外部工具、网页、素材与模型遵循各自许可。
