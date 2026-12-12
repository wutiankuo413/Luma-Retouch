# 拾光 · Luma Retouch

在 Windows 和 Android 上离线修照片。导入一张照片，先比较智能推荐的起点，再单独调整人像、背景、颜色或构图。两端可以独立使用。

[报告问题](https://github.com/wutiankuo413/Luma-Retouch/issues/new/choose) · [贡献指南](CONTRIBUTING.md) · [准备模型](MODELS.md) · [桌面操作说明](Luma/使用说明.md) · [Android 构建](LumaMobile/README.md)

![拾光工作区，内置测试照](docs/desktop.png)

## 4.0.3 有哪些变化

- Windows 启动、新建项目或移出最后一张照片都会回到空白页。想看示例可以按 F2。
- 桌面端「智修」会单独调整已识别的人脸，保留全局调色和几何参数。「脸部对比」用相同的调色查看局部差异。
- 重新处理了法令纹、眼下阴影、祛痘、美白和脸型调整。安卓端的「推荐 → 人像细修」可以在离线状态下使用。
- 「光比修复」可以单独调整暗部、高光和中间调。已经没有记录的细节无法还原。

### 同一张脸，单独比较修肤

| 原片局部 | 「明亮通透」的人像智修 |
| --- | --- |
| ![原片](docs/skin-input.png) | ![人像智修](docs/skin-result.png) |

两张图来自同一张内置样片的同一个位置。这里只运行面部处理，未加全图调色、滤镜和脸型调整。可以检查额头痘印、镜框和眼下明暗。

[人像对比实测](docs/face-compare.png) · [内嵌编辑器新旧算法对照](docs/glasses.png) · [空白起始页](docs/empty.png)

示例照片为项目生成的测试素材。戴眼镜、面部遮挡、远景小脸和极端参数仍需人工检查。桌面与手机使用不同的模型组合，结果可能不同。

## 运行和构建

这是源码仓库。大体积权重、第三方预编译运行时、签名和个人项目均不随 Git 提交。完整 AI 功能需要按 [离线资源指南](MODELS.md) 准备资源。已有可信的拾光便携文件夹时，可在源码根目录运行以下命令。脚本不会访问网络。

```powershell
py -3.12 prepare_assets.py --from-desktop "../Luma4.0.3"
py -3.12 prepare_assets.py --check
```

### Windows

目标为 Windows x64，使用 Python 3.12 和 PowerShell 7。可用的 DirectML 模型会优先使用本机显卡，部分操作使用 CPU。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Luma/requirements.txt
.\.venv\Scripts\python.exe Luma/app.py
```

可用 `& .\Luma\build.ps1` 生成便携目录。打包会重建 `dist/Luma4.0.3`，照片与个人项目请另存。

### Android

使用 JDK 21、Android SDK 35 和 Build Tools 35.0.0。最低系统版本 Android 8。安装了更新版本的系统 WebView 更适合本地 AI 工具。若只开发 Android，可通过 `py -3.12 prepare_assets.py --from-apk "你的拾光.apk" --target android` 从可信安装文件准备资源。

```powershell
& .\LumaMobile\android\build.ps1
```

构建脚本在 Windows 本地创建签名。开发者自行签名的 APK 无法直接覆盖另一把密钥签名的版本。请勿提交签名文件。

## 参与维护

1. 在 [Issues](https://github.com/wutiankuo413/Luma-Retouch/issues) 描述问题，或先讨论新的修图效果。
2. Fork 仓库，创建一个分支，提交小而明确的改动。
3. 提交 Pull Request，写清平台、操作步骤和验证结果。主仓库由维护者审核合并。

想从小任务开始，可以改进离线参数说明、增加小脸与眼镜的回归用例，或者优化安卓预览内存。详情见 [贡献指南](CONTRIBUTING.md)。

## 项目结构

| 位置 | 主要内容 |
| --- | --- |
| [Luma](Luma) | 桌面工作台、模型推理、项目文件、批量导出 |
| [Luma/prism](Luma/prism) | 桌面内嵌的精修编辑器 |
| [LumaMobile](LumaMobile) | 安卓宿主和移动编辑器 |
| [Luma/tests](Luma/tests) | 图像处理、色彩、窗口与交互测试 |
| [Luma/tools](Luma/tools) | 部分上游模型离线转换与样片工具 |

## 隐私和许可

修图默认本地运行。电脑端的手机连接默认关闭。开启后，请妥善保管临时配对码。只有主动确认提交的画面会交给配对电脑处理。不要把配对信息、真实用户照片或含有本机路径的项目文件贴到公开 Issue。

项目原创代码按 [MIT](LICENSE) 开源。第三方依赖、素材及模型遵循各自条款。见 [组件和许可](THIRD_PARTY.md)。
