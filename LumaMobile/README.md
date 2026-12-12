# 拾光 4.0.3 · Android

安卓应用包名为 local.luma.photo，与棱光分开安装，私有草稿互不影响。共享底层工具取自 PrismLab 0.8 的本地副本。web/light.js 实现单图曝光修复、红蓝预警和大图分区导出。web/land.js 提供手机端一键推荐、场景模型和分区色彩，web/connect.js 负责明确确认、回传预览及另存。android/ComputerLink.java 负责二维码读取、证书核对、会话存取和传输。电脑处理端位于 Luma/phone_link.py，桌面控制位于 Luma/mobile_panel.py。

请先参阅[模型与资源](../MODELS.md)准备本地文件。

## 构建

在项目根目录使用 PowerShell 7、JDK 21、Android SDK 35 和 Build Tools 35.0.0。ANDROID_HOME 和 JAVA_HOME 应指向对应路径。

```powershell
& .\LumaMobile\android\build.ps1
```

构建脚本首次从 Maven Central 取得 ZXing Core 3.5.3，使用本机的个人 Android 签名。更新需要原有的签名，文件保存在当前用户的 %LOCALAPPDATA%\LumaStudio\Signing。签名材料不在安装包里，保护信息绑定当前 Windows 用户。重新打包时请保留本机签名，不要公开或放进分发包。

## 开发测试

- 桌面端使用 Luma.exe --check-phone 并指定一个输出目录。此命令只会绑定本机回环地址，使用内置样片。
- tests/emulator_link.py 仅用于隔离测试模拟器 emulator-5584。测试为模拟器 10.0.2.2 签发临时证书，接收程序依然只绑定 127.0.0.1，模拟器以外的设备不能通过网络访问它。测试后结束进程，关闭测试模拟器。
- 双端交互与手机版功能以随包中文说明为准。安卓版本以单张图像为单位交给电脑处理。电脑没有文件浏览或任意命令接口。

