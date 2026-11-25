# 打包与发布

## 版本

版本号位于仓库根目录 `VERSION`。

## 本地验证

```powershell
pwsh -File .\scripts\Test-Package.ps1
```

## 生成本地安装包

```powershell
pwsh -File .\scripts\Build-Release.ps1
```

输出：

- `dist/neuro-brain-memory-system-v<VERSION>.zip`
- `dist/SHA256SUMS.txt`

## GitHub Release

`.github/workflows/release.yml` 在 `main` 分支推送时：

1. 运行验证；
2. 生成快照清单；
3. 构建 ZIP；
4. 创建或更新 `v<VERSION>` Release；
5. 上传安装包与 SHA-256 文件。

发布前应确认仓库为私有，除非已经完成许可证与隐私审查。
