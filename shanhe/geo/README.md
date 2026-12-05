# 本地史料与 GIS 工具

`GeoTools` 读取工作区中的 `xuxiake-data`，并通过 `SCHEMAS` 暴露 MCP 工具参数。训练轨迹、工作台和离线案例调用同一份实现。文本结果携带原句 ID 和来源，地图点位在结果中注明是人工选编还是候选。

```powershell
python -m shanhe.geo.prepare
python -m shanhe.geo.prepare --download --training-dem
```

第一条命令从本地数据生成候选点地图。第二条另采集桂林区的 Copernicus GLO-30 和 Sentinel-2，以及大理区的训练侧 GLO-30，并保存局部裁片、图像预览、STAC 元数据与校验值。输出默认写入 `shanhe/runtime/geo`，下载中间文件在处理后清理。该过程依赖 Pillow、NumPy、PyProj 和 Rasterio。对于本机旧版 Rasterio 1.3.9，可用 Affine 2.4.0，或复用隔离在运行目录 `_compat` 中的版本。

空间查询使用经纬度边界。缓冲区和坡度计算使用研究区对应的 UTM 米制坐标系。坡度计算在重投影后排除 NoData 和外边缘，再输出角度统计。预览和衍生裁片保留到原始数据的工件 ID。Sentinel 真彩色结果用于观察现代地表，统计值是可视化通道值。
