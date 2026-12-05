# 徐霞客行迹数据包

可用于网页地图、分日播放和选编地点校对。地图点位坐标一律按 `[经度, 纬度]` 保存。

## 文件

| 文件 | 内容与用途 |
| --- | --- |
| [全书原文和逐句文白语料](museum-text/README.md) | 数字博物馆所载 52 篇、23,060 句原文，含白话译文对齐状态、篇章与段落索引。可离线阅读、搜索和对照。 |
| [同学提供的网页项目](classmate-materials/期末汇报/index.html) · [原压缩包](classmate-materials/期末汇报.rar) | 原样保存，已解压。网页、源代码和汇报说明齐全。 |
| [原网页选编地点 GeoJSON](classmate-selected-places.geojson) | 从网页 `src/journey.js` 提取的 **41 条**。保留网页各自的阶段 ID、现代定位、证据类型、说明及出处。 |
| [江山时序站点 GeoJSON](jiangshan-xuxiake.geojson) | 11 条路线站点、10 处坐标，另附 5 条相关事件。可先做全程概览。 |
| [游记点位候选 GeoJSON](museum-xuxiake-candidates.geojson) | 1,623 条带坐标候选，覆盖 7 组游记。每条保留篇名、日期标签、原句链接和源站顺序。 |
| [分阶段播放索引](playback-index.json) | 根据源站顺序组织点位，用 `pointIds` 引用候选 GeoJSON 中的 `Feature.id`。同一阶段内，相邻且日期完整、标签相同的点位并入一组。 |
| [山水地名索引 JSON](museum-xuxiake-place-index.json) | 7,434 条地名与类别记录，合计 16,290 次原文提及。通过地名详情页可以查原句。 |
| [可筛选的 CSV 表](tables/) | 原网页选编地点、江山时序站点与事件、游记候选点位和山水地名索引各一张表。可用 Excel 筛选。 |
| [数字博物馆补充索引](museum-extras/README.md) | 含时间轴、长卷、岩洞、里程、人物、重游、专题、书影，以及点位与全文原句的关联。 |

## 游记点位覆盖

| `phaseId` | 分组 | 候选点位 | 有完整日期 | 日期不全 | 无日期标签 |
| --- | --- | ---: | ---: | ---: | ---: |
| `mingshan` | 名山游记 | 105 | 76 | 23 | 6 |
| `zhe` | 浙游日记 | 37 | 37 | 0 | 0 |
| `jiangyou` | 江右游日记 | 107 | 107 | 0 | 0 |
| `chu` | 楚游日记 | 144 | 144 | 0 | 0 |
| `yuexi` | 粤西游日记 | 432 | 432 | 0 | 0 |
| `qian` | 黔游日记 | 85 | 85 | 0 | 0 |
| `dian` | 滇游日记 | 713 | 596 | 62 | 55 |
| | 合计 | **1,623** | **1,477** | **85** | **61** |

粤西组的 432 条记录归入 102 个播放日期。源站把这组记录标为 1637 年 358 条、1638 年 74 条。播放索引保留闰月等原日期写法。

## 接入地图和补充地点

1. 全程概览可按江山时序的 `features[].properties.order` 展示。`timelineEvents` 用来补充站点背景。`approximateViaFromPrevious` 保存源项目画线用的示意控制点。
2. 分日播放可读取 `playback-index.json` 的 `phases[].frames`。每个 `frame` 包含 `dateLabel`、`datePrecision`、`year` 和 `pointIds`。按文件中的顺序依次推进，按点位 ID 从 GeoJSON 取得坐标和原句链接。
3. `datePrecision` 的 `day` 表示源标签含年、月和日，`partial` 表示标签缺字段，`undated` 表示源数据缺日期标签。`year` 是源站标出的公历年份，月、日仍用游记历法。用原标签展示日期，同日点位顺序沿用源站记录。
4. 扩充网页时，可拿 [原网页的 41 条选编地点](tables/期末汇报选编地点.csv) 对照候选点位。先按篇章、原句和地名核对，再决定是否合并。网页中的叙事阶段与数字博物馆的游记分组各有自己的 ID。不同地名写法可能指向同一地，同名也可能指不同地点。

候选坐标由数字博物馆推断，游记中的回忆、转述和地理描述也可能进入候选。发布前可查原句确认实际到访及今地位置。日内的具体到访时间和站间行走路径仍需另行考证。

## 来源和维护

- 江山时序的站点来自提交 `cdab98818826fd4306473e3ed7e4f5a773d87b00`。坐标和站点顺序沿用源数据，阶段名和卡片短标题为本次整理添加。 [项目专题](https://deanchen.me/jiangshan-map/topics/journey-xuxiake.html) · [固定版本源码](https://github.com/DeanChensj/jiangshan-map/blob/cdab98818826fd4306473e3ed7e4f5a773d87b00/js/lore_detail.js#L1027-L1039)
- 数字博物馆的地图候选和地名索引取自 2026 年 12 月 4 日的公开页面。 [行程地图](https://www.xuxiake.wiki/map) · [山水地名](https://www.xuxiake.wiki/places) · [数据说明](https://www.xuxiake.wiki/about)
- 从任意目录运行 `python <资料包目录>/build-derived.py` 可重建播放索引、同学项目选编地点的 GeoJSON 和 CSV 表。脚本使用 Python 3.10 或更高版本的标准库。
