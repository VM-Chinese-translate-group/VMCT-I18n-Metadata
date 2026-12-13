# VMCT-I18n Metadata

此仓库维护 [VM汉化组本地化补丁](https://github.com/VM-Chinese-translate-group/VMCT-I18n) 的发布清单。入口模组读取签名清单，按 Minecraft、加载器、目标模组版本及运行端选择补丁。

## 发布流程

[补丁仓库](https://github.com/VM-Chinese-translate-group/VMCT-I18n-Patches) 构建通过后，将制品上传到 GitHub Releases，再更新 `mods/` 中对应模组的数据。元数据工作流校验补丁 ZIP 的 SHA-256 与大小，把补丁镜像到 OSS 并从 ESA 验证可访问性，随后发布签名清单。

入口通过 `https://files.vmct.top/vmct-i18n/` 读取清单和补丁。GitHub Releases 提供同一份签名清单及补丁文件。补丁文件名包含目标模组、补丁版本和 SHA-256 前 12 位。清单记录完整摘要，供入口模组检查更新和校验文件。

## 维护

新增或升级补丁时，在补丁仓库的 patches 目录维护实现，合入 main 后自动构建并按模组汇总。implementation 和 sourceHash 只用于增量发布。签名清单包含 distribution 类型，多个兼容版本可以共用同一份 ZIP。每个兼容组合在清单中保留自己的版本和校验信息。补传或刷新镜像时，可在 Actions 中重新运行发布工作流。签名公钥由入口模组内置，签名私钥由本仓库的发布工作流保管。

同版本号的不同构建必须分别声明完整且唯一的 targetSha256，不能和无摘要的匹配项混用。签名目录的 count 表示基础条目数，variantCount 表示追加的同版本构建数。入口 1.0.2-dev.8 起读取两部分并按文件摘要精确选择。
