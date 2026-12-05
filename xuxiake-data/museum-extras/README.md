# 数字博物馆补充索引

各表均提供 CSV 和 JSON。CSV 可在 Excel 中筛选，JSON 的 `metadata` 保存采集时间、口径和源页面，`records` 保存数据。

| 数据 | CSV · JSON | 用途 |
| --- | --- | --- |
| 逐日时间轴 | [CSV](逐日时间轴.csv) · [JSON](逐日时间轴.json) | 38 篇、975 个日条目，每条指向当日原文。按同篇、同日期唯一匹配了 1,476 条点位候选，含粤西全部 432 条。 [时间轴](https://www.xuxiake.wiki/timeline) |
| 全书目录 | [CSV](全书目录.csv) · [JSON](全书目录.json) | 52 篇，含原书编号、分组、年份标签、字数及篇章链接。 [全书目录](https://www.xuxiake.wiki/toc) |
| 岩洞考察 | [CSV](岩洞考察.csv) · [JSON](岩洞考察.json) | 861 条记录，387 条带朝向、深浅、水文或洞内特征。粤西有 377 条，可补充岩溶主题卡片。 [岩洞图谱](https://www.xuxiake.wiki/caves) |
| 里程账本 | [CSV](里程账本.csv) · [JSON](里程账本.json) | 8 段、41 篇的汇总及 12 条日条目排行。可用于里程图表；同一材料会同时出现在不同汇总层级。 [里程账本](https://www.xuxiake.wiki/mileage) |
| 人物线索 | [人物目录 CSV](人物目录.csv) · [JSON](人物目录.json) · [原句索引 CSV](人物原句索引.csv) · [JSON](人物原句索引.json) | 7 个人物，540 条原句链接，可用于静闻、顾仆等人物专题。 [人物厅](https://www.xuxiake.wiki/figures) |
| 行程长卷 | [日序 CSV](行程长卷日序.csv) · [JSON](行程长卷日序.json) · [点位 CSV](行程长卷点位.csv) · [JSON](行程长卷点位.json) | 973 个图表日序、588 条长卷点位。保留句数、源站绘图位置和推算距家距离。长卷与时间轴各沿用其公开页面的收录口径。 [行程长卷](https://www.xuxiake.wiki/scroll) |
| 名山重游 | [CSV](名山重游对照.csv) · [JSON](名山重游对照.json) | 天台、雁宕、黄山、闽游的四组对照，含 8 篇日记的起讫、字句、地名、岩洞及里程统计。 [重游对照](https://www.xuxiake.wiki/revisits) |
| 专题选段 | [CSV](专题选段索引.csv) · [JSON](专题选段索引.json) | 243 条选段引用，涵盖湘江遇盗、静闻和岩溶考察。用 `sentenceId` 关联全文语料。 [专题展](https://www.xuxiake.wiki/exhibits) |
| 书影 | [目录 CSV](书影目录.csv) · [JSON](书影目录.json) · [本地预览图](book-images/) | 4 张书影或画像预览，保留维基共享资源出处，原书扫描可循出处查看。 [版本与书影](https://www.xuxiake.wiki/codicology) |
| 地图点位与全文 | [CSV](地图点位与语料关联.csv) · [JSON](地图点位与语料关联.json) | 1,623 个候选点位均按原句链接匹配到了全文语料。按 `pointId` 找到对应 GeoJSON 点位，按 `sentenceId` 找到原文和可用译文。 |

## 和点位表一起用

- `chapterId` 可跨目录、时间轴、人物、岩洞和点位数据关联。时间轴里的 `mapCandidateIds` 指向[点位 GeoJSON](../museum-xuxiake-candidates.geojson)的记录 ID。
- 日期沿用源站标签，月份和日保留游记历法。逐日条目包含没有匹配到地图候选的日子。匹配使用同篇章的完整日期标签，具体到访和今地定位仍需核对原文。
- 岩洞字段沿用源站从古籍中抽取的文字片段。空值保留，同名洞穴按原句区分。`placeMentionCount` 是源站给该地名的提及次数，重复出现的同名记录可能共享该数值。
- 里程 `li` 保留原单位。汇总和排行依据站方提取规则，日条目下的里数可能涵盖原文未另起日期的后续几天。 [站方数据口径](https://www.xuxiake.wiki/about)

## 归档口径

里程页提到的 5,168 条计程记录在资料包里以网页公开的汇总和排行保存。地名索引保留 7,434 条名称与类别及详情入口，逐地名的 16,290 次提及可以从详情页回查。站内检索可改用本地全文语料。 [里程账本](https://www.xuxiake.wiki/mileage) · [地名索引](https://www.xuxiake.wiki/places)
