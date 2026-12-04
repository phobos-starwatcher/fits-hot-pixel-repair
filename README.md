# FITS Hot Pixel Repair

用主暗场定位热点，修复单张原始 Bayer FITS 上的彩色亮点。在 RGB 转换前修掉异常值，可以避免一个热点被 Bayer 插值扩散成一团彩色像素。

脚本只把主暗场作为**位置参考**，不会做整帧暗场减法。已经有一组温度偏高的暗场时，可以尝试用它来找稳定的热点；做正式暗场校正仍应使用与亮场匹配的主暗场。

## 安装

需要 Python 3.10 或以上版本。在仓库目录运行：

```bash
python -m pip install -r requirements.txt
```

## 使用

```bash
python remove_hot_pixels.py light.fits master_dark.fit light_hotfix.fit
```

如果想检查哪些位置被修过，可额外输出一个 FITS 掩膜（`1` 是已修复，`0` 是未改动）：

```bash
python remove_hot_pixels.py light.fits master_dark.fit light_hotfix.fit --mask hot_pixel_mask.fit
```

- `light.fits`：单张二维原始 Bayer FITS，文件头里应有 `BAYERPAT`；请在 Bayer 转 RGB、裁切和拉伸之前运行。
- `master_dark.fit`：同一传感器、同一读出模式的主暗场。尺寸、Bayer 排列和增益应匹配，建议使用同曝光的多张暗场叠成主暗场。支持 Siril 保存的归一化浮点主暗场。
- `light_hotfix.fit`：新生成的原始 Bayer FITS，可继续用 Siril 做 Bayer 转彩色。脚本不会覆盖已有文件。

## 它怎么判断热点

1. 分开检查 Bayer 网格的四个位置。一个像素在主暗场里要明显亮于附近同相位像素，才会被标记为候选。
2. 再到亮场上核对对应位置。只有它在亮场上也突兀地亮起，且周围没有足够的亮像素支持一个真实结构，才会修补。
3. 用邻近、同一 Bayer 相位的像素中值替换确认的热点。未被选中的原始像素值保持不变。

如果想更保守，可提高 `--light-sigma`，例如：

```bash
python remove_hot_pixels.py light.fits master_dark.fit light_hotfix.fit --light-sigma 4.0
```

运行 `python remove_hot_pixels.py --help` 可查看所有参数。这个工具针对固定的孤立热像素；没有出现在暗场里的亮点会保留，普通随机噪声、暗角和灰尘需要另行处理。

用一张 DWARF 3 长焦 M42 的 30 秒单帧实测，脚本仅改变了 0.26% 的像素；校正后的 Bayer FITS 可在 Siril 中正常打开并转成 RGB。
