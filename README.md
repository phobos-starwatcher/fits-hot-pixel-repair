# FITS Hot Pixel Repair

用主暗场定位热点，修复单张原始 Bayer FITS 上的彩色亮点。在 RGB 转换前修掉异常值，可以避免一个热点被 Bayer 插值扩散成一团彩色像素。

脚本只把主暗场作为**位置参考**，不会做整帧暗场减法。已经有一组温度偏高的暗场时，可以尝试用它来找稳定的热点；做正式暗场校正仍应使用与亮场匹配的主暗场。

## 安装

需要 Python 3.10 或以上版本。在仓库目录运行：

```bash
python -m pip install -r requirements.txt
```

## 使用

在 Spyder 打开 `remove_hot_pixels.py` 后按 **F5**，或者在命令行运行：

```bash
python remove_hot_pixels.py
```

按提示先输入**主暗场 FITS 文件地址**，再输入**原始亮场 FITS 文件地址**。可以粘贴 Windows「复制文件地址」得到的带引号路径。结果默认保存在亮场旁边，文件名加上 `_hotfix`；重复运行会加上数字后缀，避免覆盖。

也可以直接指定三个地址（顺序是**亮场、主暗场、输出**）：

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

## 处理前后对照

DWARF 3 长焦，HO 双窄带，增益 60，**同一张 30 秒单帧**。两版采用相同的 Bayer 转彩色、GraXpert AI 降噪、拉伸和构图设置。右图在 Bayer 转彩色之前，用本脚本修复了 **21,935 个热像素（约占原始像素的 0.26%）**。这里的「修复前」是未运行本脚本的成片，便于对照这一步的效果。

| 热点修复前 | 热点修复后 |
| --- | --- |
| ![热点修复前的 M42](m42-before.jpg) | ![热点修复后的 M42](m42-after.jpg) |

下图是暗天空中**同一位置、100% 像素尺寸**的裁切。对比暗背景里的孤立彩点，以及附近仍然可见的星点：

![同一片暗天空的热点修复前后对照](m42-hot-pixel-crop.png)
