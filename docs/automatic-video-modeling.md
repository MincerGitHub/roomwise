# 全自动视频建模（CPU 实验）

视频录入顶部“全自动建模”上传一次后自动完成：抽帧 → YOLO11 实例分割与选帧 → Zero123++ v1.2 六视图 → 混元 hy-3d-3.1 → GLB 预览。无需选图、选视角；传统分步入口单独保留。

运行 `integrations/zero123/setup.ps1` 安装独立 Python 3.11 环境及约 5.6GB 官方权重。缓存位于项目 runtime。分割模型通过 `backend/scripts/download_segmentation_model.py` 安装，混元沿用 `.env.hunyuan` 配置。

## 自动处理规则

- 视频最多 100MB、120 秒、32 关键帧；分割所有关键帧。物品采用短时 IoU 跟踪，短暂类别抖动按空间连续性关联；低置信度检测仅用于保持跟踪，只有置信度 ≥0.65 的候选可进入建模，按置信度、面积、锐度和边缘截断评分选图。不是跨镜头重识别，同一物品可能重复。
- 每次最多三条最高分轨迹，串行 CPU 推理，同一服务只接收一条活动任务。
- Zero123 使用 float32、28 步、固定种子 42，输出六宫格及独立六视图，保存源图、结果和日志。
- 六视图角度为方位 30/90/150/210/270/330、仰角 20/-10 交替。混元不接收这些相机参数，本实验将第 1/4（从零编号）张相反方位近似映射为 front/back，元数据保存在草稿中。仰角不同，不是严格标准前后视图，方向和几何可能偏差。
- 生成视图含 AI 推测，不能恢复真实遮挡几何或尺度。预览归一化，加入可布局家具库时仍需确认实物尺寸。
- 单件失败继续下一件。任务保存在 `runtime/uploads/automatic_video/<id>/job.json`；刷新通过 localStorage 恢复查看。服务重启标记中断，不自动重复云端提交，已生成模型保留。
- 不依赖 HYImage 补图接口。

接口：`GET /api/video/automatic/status`、`POST /api/video/automatic`（multipart file）、`GET /api/video/automatic/{id}`。
测试：`PYTHONPATH=backend pytest backend/tests/test_automatic_video.py`；前端 `npm --prefix frontend run build`。

上游：https://github.com/SUDO-AI-3D/zero123plus ，https://huggingface.co/sudo-ai/zero123plus-v1.2 。固定版本记录在 integrations/zero123 的 revision 文件。代码 Apache-2.0，模型 CC-BY-NC-4.0，此集成为本机实验用途。

可通过环境变量 `ROOMWISE_MODEL_DOWNLOAD_BASE=https://hf-mirror.com` 使用备用下载镜像；元数据和 SHA256 始终取自固定版本官方仓库。下载支持八路分段续传，校验后才组装为可加载权重。安装末尾执行一次离线单步推理，成功后页面自动启用上传。正式任务使用 28 步并显示实际步数。

API 可用 `maxItems=1` 限制首次端到端验证只生成一件家具；页面默认最多三件。

## 本机实测（2026-11-29）

Intel Iris Xe 机器使用 CPU，单步检查约 31 秒，正式 28 步六视图生成约 16 分钟。`111.mp4` 自动抽出 13 帧，存在椅子误检为床和轨迹分裂；置信度门槛和空间连续性关联可过滤低置信度误检，但不能保证跨视角去重。首次测试限制一件，自动选图后完成六视图并进入混元。生成视图保留木色与横条椅背，但缺失椅脚和座面边缘有明显变形，不能视为准确复刻。

完整链路实测成功：任务 `ce26fc95a3a54d1ca2326a4fbcead846`，混元生成 `/uploads/assets/d0fd030d735e46bca4af9f20d8d0cc26.glb`，草稿 `adbfa643ef1d4f6799ce9d41c60ff5a5`。这是从视频自动选图到 GLB 的真实任务，不是模拟结果。

?? GLB ? 21.9MB?1 ? mesh?3 ?????????????????????????????????????????
