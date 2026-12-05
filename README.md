# HairGuard (Windows)

HairGuard 的 Windows 移植版：一个驻留在 Windows 系统托盘的桌面应用，通过本地摄像头实时检测手是否正在抓/拔头发，触发提醒帮助改掉拔毛（trichotillomania）习惯。

所有检测都使用 MediaPipe 本地模型（256×256 头发语义分割 + 21 点手部关键点）在本机实时完成，**画面不会被上传，也不会离开这台电脑**。

## 工作原理

1. **头发区域分割（MediaPipe Selfie Multiclass 256×256）**：与 macOS 版使用同一模型体系，逐帧分割真实头发像素区域（类别 1 = hair），不依赖人脸框，转头、低头或手遮挡面部时依然能贴合真实发型。
2. **手部关键点检测（MediaPipe HandLandmarker）**：单手模式（`num_hands=1`）检测 21 个手部关键点（指尖 + 手腕）。
3. **低开销后台监测（Hand-First + 动态降频）**：
   - 打开实时画面预览时，画面以 ~30 FPS 显示，检测以 6 FPS 运行并实时绘制头发蒙版与手部骨架。
   - 关闭窗口退到系统托盘后，采用 **Hand-First** 策略（未检测到手时完全跳过头发分割），空闲时自动降频至 2.5 FPS，检测到手后恢复 6 FPS。
4. **邻域接触判定与状态机**：
   - 检查每个指尖周围邻域（stride-2 圆形采样）的头发像素命中数，避免手指遮挡导致单像素漏判。
   - **正在抓/拔**（指尖持续接触头发区域 ~0.45s）→ 触发三通道提醒：系统提示音 + 全屏穿透红色边框闪烁 + 系统托盘通知，持续期间定时重复提醒，并自动保存一张带标注的抓拍截图。
   - Windows 锁屏时自动暂停监测，解锁后自动恢复（仅在锁屏前原本开启监测时恢复）。
5. **本地记录与统计**：
   - 每次拔毛事件结束后记录到 `%LOCALAPPDATA%\HairGuard\events.jsonl`，"统计" 标签页实时更新今日次数/时长和近 14 天趋势图。
   - 抓拍截图保存在 `%LOCALAPPDATA%\HairGuard\Screenshots\`，自动保留 14 天，支持在 "截图" 标签页按天浏览、单张删除、选择模式与鼠标框选批量删除（`Shift` 加选、`Ctrl` 反选）。

## 开发与运行（Windows 10 / 11）

要求 Python 3.10+（推荐 3.11 或 3.12）：

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装依赖
pip install -r requirements.txt

# 3. 下载官方 MediaPipe 模型到 models\ 目录
python scripts\download_models.py

# 4. 启动应用
python -m hairguard
```

> 启动时可附加 `--minimized` 参数直接静默驻留系统托盘（适合开机自启）。

## 打包为独立 `.exe`

### 方式一：GitHub Actions 云端自动构建（无需本地 Windows）

仓库已内置 [.github/workflows/build-windows.yml](.github/workflows/build-windows.yml)：
- 每次推送到 `main` 或在 GitHub Actions 页面手动触发 **Build Windows App**，都会在 `windows-latest` 上自动运行单元测试、下载模型并打包生成 `HairGuard-Windows.zip`（可在 Actions 的 Artifacts 中下载）。
- 推送 `v*` 标签（如 `git tag v1.0.0 && git push origin v1.0.0`）会自动创建 GitHub Release 并附带 `HairGuard-Windows.zip`。

### 方式二：在 Windows 本机打包

```powershell
.\build.ps1
```

打包完成后产物位于 `dist\HairGuard\HairGuard.exe`（已内置模型文件与图标资源，可直接拷贝运行）。

### 开机自启

按 `Win + R` 输入 `shell:startup` 打开启动文件夹，为 `dist\HairGuard\HairGuard.exe` 创建快捷方式，并在快捷方式"目标"末尾加上 `--minimized` 即可开机静默启动到托盘。

## 运行单元测试

```powershell
pytest
```
