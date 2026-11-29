# 团队共享的默认卧室

此目录保存首页统一使用的房间、摆放及六个家具模型。房间为 5.2 × 4.2 × 2.7 米，包含床、花格柜、圆桌、办公椅、落地灯和空调；尺寸、朝向、锁定状态均来自已确认的本项目默认示例。

模型为本项目已有 Hunyuan 生成资产的展示副本，来源于项目 [Hunyuan Release](https://github.com/MincerGitHub/roomwise/releases/tag/Hunyuan)。它们不是本团队训练的模型权重，也不是实测家具。贴图使用原有 1024 像素预览版本，几何及正面校正沿用原默认示例。此处不含 Low Poly Furniture Pack 素材、输入照片、用户数据库或 API 配置。

`scene.json` 是统一默认值；`manifest.json` 列出六个单文件 GLB 的大小和 SHA-256。后端读取此预设时检查模型并将缺少的 GLB 复制到本机 `runtime/uploads/assets`，使旧的模型加载与碰撞路径继续可用。已有同内容文件不重写，同路径的不同内容也不会被覆盖。文件随源码检出，首次启动不需要下载模型或请求计费接口。

默认使用 `ROOMWISE_STARTUP_PRESET=shared`，优先于各电脑旧的 `runtime/default-scene.json`。需要个人首页时显式设置 `ROOMWISE_STARTUP_PRESET=local`，使用旧的本地预设；设置为 `basic` 则打开不含外部模型的基础示例。后两种均不会删除共享预设或保存方案。

队友同步项目后，需要重建前端并重启后端。源码 ZIP 也包含此目录，不必复制另一台电脑的数据库、上传照片或密钥。生成资产的来源和应用代码的许可分开说明，应用根目录的 MIT 许可不自动代替上游模型服务条款。
