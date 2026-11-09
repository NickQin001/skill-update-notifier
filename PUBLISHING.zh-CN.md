# 发布说明

当前源码版本：0.3.0-beta.1，定位为测试版。GitHub使用v0.3.0-beta.1预发布标签，SkillHub以CLI提交回执与公开版本分别核验；提供ZIP不等于平台审核。

## 发布物

- skill-update-notifier-0.3.0-beta.1-github.zip：Skill目录、可复跑测试及公开项目说明。
- skill-update-notifier-0.3.0-beta.1-skillhub.zip：15个白名单安装文件，根目录SKILL.md增加SkillHub所需slug/version/displayName/summary/license/homepage。功能正文与GitHub核心一致，其余14文件相同。
- SHA256SUMS.txt：两个附件的摘要。

两包不包含作者本机配置、状态、私有路径或用户对话。SkillHub专用frontmatter包含平台字段；核心Skill保留Codex兼容frontmatter。不要将整个研发目录上传。

## 更新内容

公开来源检查不再依赖本机读取；首次实际使用按能力生成本机短入口，后续复用；可选Codex扩展保留安全启动、去重和提醒偏好。新版本不包含安装/覆盖执行器，也不会自动升级旧安装。

发布定位和验证边界见[VALIDATION.md](VALIDATION.md)。旧提醒接入需要单独迁移与原生审核；不能直接覆盖运行时文件后重算摘要放行。

## 历史版本

0.2.1与0.2.0的标签、预发布附件保留，见[CHANGELOG.md](CHANGELOG.md)。2026-11-09发布前公开API已能看到SkillHub 0.2.1；旧文档中“未上传0.2.1”的说法只描述较早时间点。
