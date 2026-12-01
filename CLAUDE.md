# Claude Code 入口

本仓库的项目级 AI 协作规范统一维护在 [AGENTS.md](AGENTS.md)。开始任何代码、配置、迁移或文档改动前，必须完整阅读该文件，并遵守其中引用的 [编码规范](docs/CODING_STANDARDS.md)。

Claude 专属约定：

- 不要复制或覆盖 `AGENTS.md` 中的规则；需要新增跨助手规则时只修改 `AGENTS.md`。
- 策略构建、策略优化、市场日报、个人预测与经验卡任务使用 `.claude/skills/` 下的同名技能（与 `.agents/skills/` 保持同步，去掉 Codex 专属的 `agents/openai.yaml`）；与 Codex 同名技能的共同边界以 `AGENTS.md`、当前 schema 和 CLI 为准。
- 策略优化任务使用 `.claude/skills/strategy-optimizer/`；运行命令前以当前 CLI `--help` 为准。
- 研究战役（自动研究循环）使用 `.claude/skills/research-campaign/`；被 `research campaign run` 启动的 headless 会话按任务卡角色读取其中的 `references/researcher.md` 或 `references/reviewer.md`。
- `.claude/settings.json` 只管理 Claude 插件启用状态，不存放业务架构或安全规则。
