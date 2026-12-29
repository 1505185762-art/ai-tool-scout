# 轻量工作流（V3）

Python 3.10+ 标准库，无强制安装。Windows 的商店 Python 若不可用，复用已有解释器。所有路径由调用方选定，临时数据不要长期备份。

从 Skill 根目录出发：

1. `python -B scripts/quick_scout.py route "<分享内容，允许多个链接>"`
2. 单条 B站公开采集：`python -B scripts/quick_scout.py collect "<链接>" --out <临时目录>`，默认各不超过25根评论与25回复、最多2个根评论页和3个楼中楼请求；热门及最新只是样本，数据入口返回风控或不可访问就停止。返回 collection.json、description.txt、comments.json、可选 subtitle.json 和 evidence.json。不要循环重试或改签名。未安装第三方抓取器时不要为日常短视频扩大依赖。
3. 抖音、小红书以及其他无法直接访问的平台：普通授权浏览器先打开用户原链接，观察正文/图文/关键帧和可见评论，不读隐藏账号凭据。若已登录则可正常浏览已有权限的评论；未登录只读公开内容。遇到登录、验证码或访问限制，不绕过。用户若明确要求更多并同意登录再走正常授权方式。将可见信息写到 JSON：
   `{"source":"原分享或已确认作品链接","title":"实际标题","description":"可见正文/摘要","visual_notes":"第2图或00:08证据","reported_comments":69,"coverage_note":"公开可见，余下需登录","comments":[{"id":"真实ID（拿不到时标visible-1）","text":"评论","likes":2,"parent_id":""}],"transcript":[{"start":0,"end":2,"text":"真实字幕"}]}`
   缺失字段留空，点赞10+或未显示记未知，不能当作精确数字。图文不伪造时间。命令 `python -B scripts/quick_scout.py import-browser --input browser.json --out <临时目录>`。
   现有 Bili Note（Rimagination）适合字幕/评论归档；JefferyHcool/BiliNote 是另一个图文笔记工具，截图/时间定位可借鉴。二者均为**可选**，非默认依赖。不要安装或复制第三方签名/浏览器 Cookie。
4. 多视频：给每个确认不同的作品准备 evidence.json，一次运行 `python -B scripts/quick_scout.py merge a/evidence.json b/evidence.json --out combined.json`。它按作品 ID 去重、合并实际资源、保留每个作品的 V1/V2 标签和不同来源，不能把不同平台评论总数直接加总成全量。AI 只生成**一个** outline.json，同义观点合并；在节点的 source_label 及 source_url 中列对应作品，独立反例保留。不要平均/叠加重复工具的星级；保留各自实际出处。仅提及名称的项目核实官方身份后合并。
5. 小索引：用户允许跨视频合并和提示重复时，使用一个本地 JSON 文件作为滚动索引（最多200个条目，只保存规范化作品ID、来源、标题、短摘要、概念键和资源身份，不保留评论/字幕/身份凭据）。推荐位置 `~/.cache/ai-tool-scout/history.json`。另一 AI 可指定自己的索引路径；需要共享历史才复制该小文件。 `python -B scripts/quick_scout.py history --index <索引路径>` 查看最近20条短信息。 `history --index <路径> --evidence evidence.json --outline outline.json` 比较同源、完全相同概念键与资源。语义相同的概念由 AI 统一稳定简短 key，例如“需求对齐”“实证验收”，不是依赖机器自行猜同义词。
6. 简明 outline 推荐结构：
   `{"title":"标题","summary":"一句核心","content_type":"tool|study|creative|general","lead":{"worth_watch":"新增价值","worth_use":"是否适用","next":"一个下一步"},"concepts":["需求对齐","实证验收"],"new_takeaways":["真正新增的一句话"],"nodes":[{"label":"主节点","note":"简短说明","source_label":"V1","source_url":"确认的源链接","timestamp":"00:15","timestamp_confirmed":true,"children":[]}],"comment_notes":[{"note":"一句关键评论","comment_id":"真实来源/点赞"}],"ai_notes":["简短实践建议"],"extra_resources":[],"tool_reviews":[],"limitations":[]}`
   不用强凑所有字段；如果无新增就说与哪条相同。 `python -B scripts/quick_scout.py report --evidence combined.json --outline outline.json --out result.html --index <路径> --remember` 自动提示重复来源，并仅在明确 --remember 时写入索引。旧 render 入口仍支持。简短问题直接答复即可，不强制制造 HTML。
7. 时间戳：B站可信 BV/av canonical 链接为 `?t=秒`，多P保留 `p` 并追加 t；YouTube 支持公开 t 参数。仅在已知具体真实时间并设置 timestamp_confirmed 时生成定位链接，实际播放未逐一测试时不能宣称跳转实测成功。抖音/小红书保留显示时间，图文写图号。可选截图：已取得的授权原帧可另放在临时目录，允许 6 张、每张≤350KB 的 PNG/JPEG，优先1–3张；manifest 为 `[{"id":"f1","file":"frame.jpg","caption":"截图时间"}]`，node 加 frame_id，report 加 --frames <manifest.json>；路径必须是 manifest 同目录下文件，不自动下载，不影响未取得截图的正常输出。
8. 省额度：prepare 记录真实字符数与本地压缩耗时，collect 记录采集时间，report 返回渲染时间；若已拿到可信客户端 usage，可以给 outline.metrics 填 `{"input_tokens":123,"usage_source":"真实客户端计数"}`，否则明确未知。不能把原文字符数当 Token。
9. 测试：`python -B scripts/video_pipeline.py self-test` 和 `python -B scripts/quick_scout.py self-test`。MCP 可选已有官方 SDK，提供 detect、collect_light_public、import_visible_browser_data、merge_video_evidence、compare_recent_videos、prepare/read/render 等工具。未配置 SDK 的客户端不要谎称已联通。只支持工具执行的 Agent 运行 CLI，普通聊天仅接收证据。
