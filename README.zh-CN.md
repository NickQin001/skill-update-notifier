# Skill 更新检查

[English](README.md) | 简体中文

**0.3.0-beta.1 测试版：公开来源检查、首次宿主适配、可选 Codex 提醒。**

只检查用户点名且来源已确认的 Skill；不代为安装、覆盖或发布更新。

## 这一版解决什么

- 默认真正只查公开 GitHub/SkillHub 来源；本机比较必须单独获得当次授权。
- 首次使用按实际能力选模式，在包外保存小配置与短入口；日常复用，不重复加载所有宿主说明。换环境或能力失效时重新核验。
- 不按 Codex、Grok Bot、元宝或豆包的产品名猜能力。不能持久保存的环境明确降级，不能承诺下次免判断。
- 可选 Codex 扩展保存来源、去重、检查/提醒周期和推迟/跳过/关闭选择；需主动启用并完成原生审核。
- 保留固定摘要启动、资源预算和隔离执行。扩展登记、检查、完成、Stop不读被跟踪Skill目录；模型登记不是完整使用统计。

## 安装与使用

从 [v0.3.0-beta.1](https://github.com/NickQin001/skill-update-notifier/releases/tag/v0.3.0-beta.1) 下载，核实当前助手实际支持的Skill目录，再放入完整的skill-update-notifier文件夹。保留scripts和references；已有安装先备份、核对差异。

主入口：[SKILL.md](skill-update-notifier/SKILL.md)。首次宿主适配按[说明](skill-update-notifier/references/host-setup.md)执行，生成用户自己的本机短入口；包内不携带作者配置。

通用检查需要Python 3.10+，GitHub来源另需Git；Codex首次接入工具需要Python 3.11+。运行时无第三方Python依赖。

在Skill目录内运行，尖括号仅说明参数类型，必须替换为核实值：

```text
python scripts/check_updates.py --public-only --repo <已确认GitHub仓库URL> --subdir <已确认子目录> --source-confirmed --format json
python scripts/check_updates.py --public-only --skillhub-slug <已确认slug> --source-confirmed --format json
```

公开检查不能证明本机一致；首次无基线只是建立观察。完整参数与状态见[命令说明](skill-update-notifier/references/usage.md)。

可选[Codex接入](skill-update-notifier/references/first-use.md)会拒绝覆盖已有提醒状态。旧用户应单独审查迁移与重新审核Hook，不能把首次安装工具当自动升级器。本机能力缓存不保存读取其他Skill的长期授权。

## 验证与局限

发布前Windows/Python 3.13下123项离线回归通过；真实GitHub/SkillHub公开读取成功。B独立验证了较早合并核心的13个场景；其后新增宿主缓存仅由主流程测试。详见[验证记录](VALIDATION.md)。

各产品真实加载、原生提醒送达、跨系统兼容及tokens节省量仍待实测。不会为了节约tokens省略运行时安全校验。

```text
python -B -X utf8 -m unittest discover -s tests -v
```

通过[Issues](https://github.com/NickQin001/skill-update-notifier/issues)反馈具体问题，删除凭证、个人路径和私人内容。MIT许可。
