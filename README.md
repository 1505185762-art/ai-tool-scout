# ai-tool-scout

低 Token 的跨平台视频、图文与评论侦察 Skill：提取有价值的知识、资源网址、GitHub 项目，生成简洁的导图与行动建议。支持多个链接合并与重复内容去重。

**Lightweight video and tool research agent skill.** Summarize evidence, filter important comments, deduplicate resources, and produce an optional offline HTML report.

## 使用

将本仓库作为 `ai-tool-scout` Skill 安装到支持 Agent Skills 的客户端（安装目录与调用方式由客户端决定）。Codex 支持时可输入：

```text
$ai-tool-scout 分析这些视频和重要评论，合并重复资源，给我简短导图和建议。
```

### 采集范围

- B站：有限公开数据、字幕与评论样本；风控或访问限制时停止或采用正常授权浏览器。
- 抖音、小红书：授权浏览器可见证据导入，不承诺自动完整抓取。
- YouTube：授权可见证据或已安装的公开元数据工具；视频未取得时标明缺口。
- 重要评论、资源与评分都保留证据，AI 补充判断；GitHub Stars 作为热度，不伪造评价或未取得内容。
- Python 3.10+ 标准库可跑核心命令，MCP 是可选接口（需要自行安装 mcp），脚本不直接调用付费模型。HTML 报告可选，非强制。

```bash
python -B scripts/quick_scout.py route "https://b23.tv/abc"
python -B scripts/quick_scout.py self-test
python -B scripts/video_pipeline.py self-test
```

批量合并、浏览器证据导入、HTML 和 MCP 配置详见 [轻量操作](references/quick-workflow.md) 与 [平台适配](references/video-platforms.md)。示例链接仅用于格式识别，不对应真实作品。实时数据与评论是否可读取决于平台、授权和环境；未验证的内容不冒充已看。请仅处理有权使用的内容，不上传用户隐私或绕过访问限制。

本 Skill 采用 MIT。引用的外部工具、网页、素材与模型适用其各自许可。
