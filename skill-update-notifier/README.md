# Skill 更新检查 0.3.0-beta.1

把公开版 0.2.1 的轻量用时规则与本机开发版的安全校验、去重和偏好管理合并。当前为测试版；实际上线状态以原仓库发布页及平台公开记录为准。

- 通用模式只查 GitHub/SkillHub 公开来源，不读已安装的 Skill。
- 首次按实际能力适配并在包外保存短入口；日常只读小配置，环境变化或用户要求重配时才重新判断。不能持久保存的环境明确降级。
- 明确授权本机比较时，单独向检查器传入该目录。
- Codex 提醒扩展可选，默认关闭接入；其登记、用时检查、任务收尾和 Stop 均不读取被跟踪 Skill 的目录。
- 扩展保留原状态表和偏好；旧本机比较缓存不会作为新公开检查的有效结果。旧安装路径只是元数据。
- 不提供安装、替换、发布执行器。没有后台服务，不把模型登记当完整使用统计。

入口：[SKILL.md](SKILL.md)。命令：[references/usage.md](references/usage.md)。启用扩展：[references/first-use.md](references/first-use.md)。

通用检查需要 Python 3.10+，GitHub 来源另需 Git；首次接入工具需要 Python 3.11+。仅 Windows 已做本轮验证，真实宿主事件与用户可见提醒需另行验收。

MIT；来源为 [NickQin001/skill-update-notifier](https://github.com/NickQin001/skill-update-notifier)。本测试版不表示该仓库已发布它。
