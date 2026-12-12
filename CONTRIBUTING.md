# 一起维护拾光

欢迎直接 [新建 Issue](https://github.com/wutiankuo413/Luma-Retouch/issues/new/choose)，或提交 Pull Request。维护者会审核并合并。无需申请仓库写入权限。

## 提交改动

1. Fork 后从 `main` 新建分支。一次尽量处理一个问题。
2. 修改人像算法时，请在相同输入、同样调色和相同倍率下比较。写出具体滑杆数值。若改动桌面内嵌的 `skin.js` 或 `geometry.js`，同时检查 Android 中的对应文件。
3. 提交到自己的 Fork，向本仓库的 `main` 提交 Pull Request。说明修复内容和已验证的平台，也欢迎说明未验证的部分。

## 验证

按改动选择有帮助的检查。使用项目内置样片或可公开的测试图，不要上传他人的照片、聊天截图、配对码、签名材料或个人草稿。

- 快速检查可运行 `python -m compileall -q Luma LumaMobile` 和 `node LumaMobile/tests/light.cjs`。
- 准备好桌面依赖后，可以运行 `python Luma/tests/exposure402.py` 和 `python Luma/tests/revision4.py`。
- 准备完整资源后，使用 `python Luma/app.py --check-native build/check` 测试窗口、清空项目、智修和导出。用 `--check-local` 额外检查样片室及两个编辑器的传图。
- 测人像时至少看一张戴眼镜的脸和一张侧脸，尝试低、中、高强度，并核对撤销、保存和局部边缘。建议同时记录 0 和 100 的效果，避免只看缩略图。

## 问题和建议

描述版本、平台、复现步骤、预期与实际差异。修图效果问题可附可公开的局部测试图，移除元数据。安全或隐私问题请先私下联系维护者，公开页面不要粘贴密钥或私密照片。

提交代码表示你有权分享该改动，并同意按本项目适用的许可发布。第三方代码请附来源与许可。
