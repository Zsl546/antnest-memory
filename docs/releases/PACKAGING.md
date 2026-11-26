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

- `dist/treering-memory-v<VERSION>.zip`
- `dist/SHA256SUMS.txt`

## GitHub Release

`.github/workflows/release.yml` 在推送与 `VERSION` 一致的 `v<VERSION>` 标签时：

1. 运行验证；
2. 生成快照清单；
3. 构建 ZIP；
4. 创建或更新 `v<VERSION>` Release；
5. 上传安装包与 SHA-256 文件。

发布前应确认仓库为私有，除非已经完成许可证与隐私审查。

发布步骤：

```powershell
git push origin main
git tag -a v1.2.0 -m "TreeRing Memory v1.2.0"
git push origin v1.2.0
```

标签与 `VERSION` 不一致时，Release 工作流会主动失败，避免误发版本。
