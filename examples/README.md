# 离线演示：两个合成视频 → 一份简明报告

这是**合成测试输入**，不是视频转写、真实用户评论或真实评测，不包含任何个人资料。仅用于验证数据处理、去重和报告渲染。

- [video-a.json](video-a.json)、[video-b.json](video-b.json)：两份人工生成的浏览器证据。每份包含一个相同 GitHub 项目的链接（仓库和 Releases 页）、实质评论样例和水评样例。
- [outline.json](outline.json)：人工编写的示例导图数据，不冒充实际模型分析。
- [demo.html](demo.html)：脚本真实生成的离线报告。下载该文件，在浏览器中打开即可看到排版、导图及资源出处。

实际运行：**两个不同来源 → 一个去重后的资源**，保留 V1、V2 两个出处，不合并为重复工具评价。没有获取实时评价、星数或字幕，因此不伪造评分。

从仓库根目录复现（Python 3.10+，不需要登录、网络采集或 API）：

```bash
python -B scripts/quick_scout.py import-browser --input examples/video-a.json --out demo-work/a
python -B scripts/quick_scout.py import-browser --input examples/video-b.json --out demo-work/b
python -B scripts/quick_scout.py merge demo-work/a/evidence.json demo-work/b/evidence.json --out demo-work/combined.json
python -B scripts/quick_scout.py report --evidence demo-work/combined.json --outline examples/outline.json --out demo-work/demo.html
```

此演示只验证离线证据处理与报告生成。真实视频采集、实际评论范围和 AI 推荐效果受权限、平台及输入影响。不要用合成素材当作真实结果。
