# 第三方资源、数据和自主实现边界

核查日期：2026-11-22（增加GLB导入与InstantMesh兼容补丁；其余依赖版本以锁定文件为准）。这是实际实现清单；资源可下载不自动表示可公开再分发。正式参赛请团队核对最终版本、展示内容和必要授权。

| 项目 | 使用方式与版本 | 来源/许可 | 本次实现边界 |
| --- | --- | --- | --- |
| LEGO-Net研究方法 | 参考家具属性、扰动训练、迭代重排思想；未加载作者权重或直接部署其程序 | [论文项目](https://ivl.cs.brown.edu/research/lego-net.html)、[上游代码MIT](https://github.com/QiuhongAnnaWei/LEGO-Net) | 数据处理、73,604参数网络、训练、API、几何与编辑代码为本次实现；方法借鉴不称算法首创 |
| LEGO-Net预处理3D-FRONT | 本地读取5892个卧室记录，按住宅重新划分；作者包SHA见data_manifest.json | [作者数据入口](https://github.com/QiuhongAnnaWei/LEGO-Net#downloads)；数据使用条件和代码MIT分开 | 原始数据、缓存、源布局图及数据衍生权重不放公共源码包；具体训练/评审展示权利仍需按版本核对 |
| PyTorch | 2.8.0+cpu，训练及推理 | [官方](https://pytorch.org/)、BSD-style及依赖许可 | 使用标准Transformer层，未声称训练大语言模型或三维网格生成模型 |
| FastAPI / Uvicorn / Pydantic | 0.143.0 / 0.54.0 / 2.14.0，HTTP与输入验证 | 各发行包MIT/BSD许可，实际锁定requirements.txt | 本次编写场景版本、文件检查与API逻辑 |
| NumPy / SciPy / Shapely | 2.5.4 / 1.18.1 / 2.2.0 | BSD-style / BSD-style / BSD-3-Clause及GEOS依赖 | 本次几何规则、近似通路检查与生成搜索，不声称符合建筑规范 |
| React / React DOM | 18.3.1 | [MIT](https://github.com/facebook/react) | 本次中文界面与状态管理 |
| Three.js | 0.175.0，程序化家具、相机、glTF加载 | [MIT](https://github.com/mrdoob/three.js) | 家具简模自行生成；网格仅为示意，不是扫描实物或商品 |
| Vite / TypeScript / Lucide | 6.1.0 / 5.7.3 / 0.468.0 | MIT / Apache-2.0 / ISC，锁定package-lock.json | 构建与图标，包含上游LICENSE/NOTICE义务 |
| Playwright | 1.51.1，浏览器验证 | Apache-2.0 | 测试安装的Edge，不把浏览器二进制打包 |
| YOLOX-Tiny ONNX | 官方0.1.1rc0发布，20,219,662字节 | [官方仓库Apache-2.0](https://github.com/Megvii-BaseDetection/YOLOX)，发布未另附模型条款；来源与SHA、上游LICENSE在artifacts/detectors | 现成COCO模型，不是本团队训练；本次写抽帧、短时IoU关联、候选确认流程。公开打包前复核具体权重条款 |
| ONNX Runtime / OpenCV-headless / Pillow | 1.31.0 / 5.0.0.93 / 12.3.0 | MIT / Apache-2.0及内含组件 / HPND等 | 视频工程测试不等于真实清点准确率 |
| 中文命令 | 离线限定解析＋可选语言模型意图层 | 意图结构、校验、执行与保护由本次实现 | 已接入 DeepSeek，本机由用户配置密钥；未从零训练或微调语言模型，语言理解与自训布局网络分开披露 |
| DeepSeek API | 当前使用 `deepseek-flash`，兼容聊天接口与 `json_object`；已完成3次真实工程调用 | [官方接入文档](https://api-docs.deepseek.com/)、[JSON模式](https://api-docs.deepseek.com/guides/json_mode/)；适用服务条款与账户计费 | 外部模型，不是本团队训练；只发送文字与结构化房间/家具信息，不发送照片或网格。3例暴露锁定遗漏和执行分流问题，不能当成3/3理解准确或审美证明 |
| 成组布局模板 | 床与床头柜、桌椅、柜体背面靠墙的候选与有限搜索 | 本次实现；与研究方向参考分开 | 规则来源如实标注，不计为训练网络生成；当前未做独立人工设计偏好验证 |
| InstantMesh / Zero123++ | 使用预训练模型作图片到网格重建；兼容补丁固定InstantMesh提交`08822c52fdc399b93ea00e4fa9e596344ed52ccc` | [InstantMesh上游](https://github.com/TencentARC/InstantMesh)根Apache-2.0；部分文件含其他第三方声明；各模型权重条件单独适用 | 顶点色GLB、三视图槽位、设备选择、缓存与日志适配由本项目修改；模型非本团队训练。补丁、许可副本和修改范围见`integrations/instantmesh`，不分发模型权重和上传图片 |
| AI辅助工作 | 调研、编码、测试、报告初稿由助手参与 | 相关工具适用条款 | 团队须实际审读、复跑、修改并如实披露；生成内容不当然构成团队独立原创权利 |

`LICENSE`仅用于本次新增的应用与实验代码，上游与数据保留原条款。依赖的版权、LICENSE和必要NOTICE应随合法分发方式保留，不能把所有内容统称MIT。

建议可公开：本次代码、约束评价、指令测试、自己制作的场景、运行说明、聚合指标。建议受限：数据来源布局NPZ、源房间轮廓缓存、3D-FUTURE素材、来源于受限数据的图表/权重（授权未确认前不公开）。`scripts/package_source.py`遵守此范围，只生成本地包，不执行发布。

本地演示使用的上传视频、照片、户型和保存场景不随源码包自动分发。若加入真实用户素材，单独取得使用与展示授权。

`demo/startup-bedroom` 是项目明确纳入共享的六个 Hunyuan 生成 GLB 展示副本，来源为本项目已有 Hunyuan Release。它们随统一首页配置分发，不包含生成输入照片、用户保存数据库或受限的 Low Poly Furniture Pack 模型；清单及校验值见目录内 `manifest.json`。生成资产不作为团队训练的模型权重，展示尺寸属于估算值，来源与应用代码许可分开记录。

`runtime/language.local.json`、API密钥及进程环境不是源码或参赛素材，不打包、截图或公开。自动回归显式禁用语言提供方并使用隔离后端8766，避免调用生产8765上已配置的计费接口。`artifacts/interaction_checks/deepseek_live_commands.json` 记录的是自制场景三次实际响应；修复后未追加真实调用，不能将模拟回归作为模型覆盖率。
