# units.py / unit.py 接口速查（操作 + 统计）

说明：延续 `bot_ai.py` 的整理方式，只列对外常用接口；`__init__`、`__repr__`、`__eq__` 等通用魔术方法默认不展开。

## units.py（`Units` 集合）

### 操作接口（集合筛选/变换）

| 接口 | 简短说明 |
| --- | --- |
| `from_proto(units, bot_object) -> Units` | 从原始 proto 批量构造 `Units` 集合。 |
| `__call__(unit_types) -> Units` | 语法糖，等价于 `of_type` 按类型过滤。 |
| `copy() -> Units` | 返回当前集合的浅拷贝。 |
| `take(n) -> Units` | 取前 `n` 个；`n` 超过数量时直接返回原集合。 |
| `random_or(other) -> Unit` | 非空随机返回一个单位；空集合返回 `other`。 |
| `random_group_of(n) -> Units` | 随机抽取 `n` 个单位子集；`n<=0` 返回空集。 |
| `in_attack_range_of(unit, bonus_distance=0) -> Units` | 过滤出在给定单位攻击范围内的单位。 |
| `closer_than(distance, position) -> Units` | 过滤出距离小于阈值的单位。 |
| `further_than(distance, position) -> Units` | 过滤出距离大于阈值的单位。 |
| `in_distance_between(position, distance1, distance2) -> Units` | 过滤出距离在区间 `(distance1, distance2)` 的单位。 |
| `closest_n_units(position, n) -> Units` | 返回最近的 `n` 个单位。 |
| `furthest_n_units(position, n) -> Units` | 返回最远的 `n` 个单位。 |
| `in_distance_of_group(other_units, distance) -> Units` | 过滤出距离另一组任意单位小于阈值的单位。 |
| `n_closest_to_distance(position, distance, n) -> Units` | 返回与目标“距离值最接近”的 `n` 个单位。 |
| `n_furthest_to_distance(position, distance, n) -> Units` | `n_closest_to_distance` 的反向版本。 |
| `subgroup(units) -> Units` | 把可迭代单位包装成同 Bot 上下文的 `Units`。 |
| `filter(pred) -> Units` | 按谓词过滤，返回新 `Units`。 |
| `sorted(key, reverse=False) -> Units` | 自定义键排序后返回新 `Units`。 |
| `sorted_by_distance_to(position, reverse=False) -> Units` | 按到目标距离排序（内部做了更快路径）。 |
| `tags_in(other) -> Units` | 按 tag 白名单过滤。 |
| `tags_not_in(other) -> Units` | 按 tag 黑名单过滤。 |
| `of_type(other) -> Units` | 按 `UnitTypeId` 过滤（单个/集合均可）。 |
| `exclude_type(other) -> Units` | 排除指定 `UnitTypeId`。 |
| `same_tech(other) -> Units` | 按“科技等价”过滤（如 `Hatchery/Lair/Hive`）。 |
| `same_unit(other) -> Units` | 按“单位形态等价”过滤（如飞行/地面同源单位）。 |

### 统计/查询接口

| 接口 | 简短说明 |
| --- | --- |
| `amount -> int` | 集合单位数量。 |
| `empty -> bool` | 集合是否为空。 |
| `exists -> bool` | 集合是否非空（`not empty`）。 |
| `find_by_tag(tag) -> Unit | None` | 按 tag 查找，找不到返回 `None`。 |
| `by_tag(tag) -> Unit` | 按 tag 查找，找不到抛 `KeyError`。 |
| `first -> Unit` | 返回第一个单位（空集合会断言失败）。 |
| `random -> Unit` | 返回随机单位（空集合会断言失败）。 |
| `closest_distance_to(position) -> float` | 到目标最近距离。 |
| `furthest_distance_to(position) -> float` | 到目标最远距离。 |
| `closest_to(position) -> Unit` | 返回最近单位。 |
| `furthest_to(position) -> Unit` | 返回最远单位。 |
| `in_closest_distance_to_group(other_units) -> Unit` | 返回“离另一组最近”的我方单位。 |
| `center -> Point2` | 集合几何中心点。 |
| `selected -> Units` | 被人类玩家选中的单位子集。 |
| `tags -> set[int]` | 当前集合全部单位 tag 集合。 |
| `ready -> Units` | 已完成（`build_progress == 1`）单位/建筑。 |
| `not_ready -> Units` | 未完成单位/建筑。 |
| `idle -> Units` | 空闲单位/建筑。 |
| `owned -> Units` | 我方单位（已标记为 Deprecated）。 |
| `enemy -> Units` | 敌方单位（已标记为 Deprecated）。 |
| `flying -> Units` | 飞行单位。 |
| `not_flying -> Units` | 非飞行单位。 |
| `structure -> Units` | 建筑单位（Deprecated）。 |
| `not_structure -> Units` | 非建筑单位（Deprecated）。 |
| `gathering -> Units` | 正在采集的工人。 |
| `returning -> Units` | 正在回程交资源的工人。 |
| `collecting -> Units` | 正在采或回程的工人。 |
| `visible -> Units` | 当前可见单位子集。 |
| `mineral_field -> Units` | 矿点单位子集。 |
| `vespene_geyser -> Units` | 气矿单位子集。 |
| `prefer_idle -> Units` | 按“空闲优先”排序后的集合。 |

## unit.py（`Unit` 单位）

### 操作接口（会生成命令）

| 接口 | 简短说明 |
| --- | --- |
| `train(unit, queue=False, can_afford_check=False) -> UnitCommand | bool` | 训练单位，自动映射 creation ability，默认会扣资源。 |
| `build(unit, position=None, queue=False, can_afford_check=False) -> UnitCommand | bool` | 建造/变形单位；建气矿时 `position` 必须是气井 `Unit`。 |
| `build_gas(target_geysir, queue=False, can_afford_check=False) -> UnitCommand | bool` | 按种族自动选择气矿建筑类型并下命令。 |
| `research(upgrade, queue=False, can_afford_check=False) -> UnitCommand | bool` | 研究升级，参数是 `UpgradeId`（非 `AbilityId`）。 |
| `warp_in(unit, position, can_afford_check=False) -> UnitCommand | bool` | 折跃单位，自动转换为 warpgate 技能并扣资源/人口。 |
| `attack(target, queue=False) -> UnitCommand | bool` | 攻击单位或点位。 |
| `smart(target, queue=False) -> UnitCommand | bool` | 通用右键命令（Smart）。 |
| `gather(target, queue=False) -> UnitCommand | bool` | 采集命令，目标应为矿点/气矿建筑。 |
| `return_resource(queue=False) -> UnitCommand | bool` | 回城交资源到最近主基地。 |
| `move(position, queue=False) -> UnitCommand | bool` | 移动（可跟随单位或去点位）。 |
| `hold_position(queue=False) -> UnitCommand | bool` | 保持位置，不主动移动。 |
| `stop(queue=False) -> UnitCommand | bool` | 立即停止，但后续可能因战斗等重新移动。 |
| `patrol(position, queue=False) -> UnitCommand | bool` | 巡逻命令，可队列多个点。 |
| `repair(repair_target, queue=False) -> UnitCommand | bool` | SCV/MULE 修理命令。 |
| `__call__(ability, target=None, queue=False, subtract_cost=False, subtract_supply=False, can_afford_check=False) -> UnitCommand | bool` | 底层通用下单入口（已标注 Deprecated）；会按配置返回 `UnitCommand` 或直接经 `do()` 执行并返回布尔值。 |

### 统计/查询接口

提示：`orders` 之后的一部分字段对敌方/快照单位可能不完整。

| 接口                                                                                                                   | 简短说明                     |                       |                    |
| -------------------------------------------------------------------------------------------------------------------- | ------------------------ | --------------------- | ------------------ |
| `type_id -> UnitTypeId`                                                                                              | 单位类型 ID。                 |                       |                    |
| `name -> str`                                                                                                        | 单位名称。                    |                       |                    |
| `race -> Race`                                                                                                       | 单位种族。                    |                       |                    |
| `tag -> int`                                                                                                         | 单位唯一 tag。                |                       |                    |
| `is_structure -> bool`                                                                                               | 是否建筑。                    |                       |                    |
| `is_light -> bool`                                                                                                   | 是否轻甲。                    |                       |                    |
| `is_armored -> bool`                                                                                                 | 是否重甲。                    |                       |                    |
| `is_biological -> bool`                                                                                              | 是否生物。                    |                       |                    |
| `is_mechanical -> bool`                                                                                              | 是否机械。                    |                       |                    |
| `is_massive -> bool`                                                                                                 | 是否巨型。                    |                       |                    |
| `is_psionic -> bool`                                                                                                 | 是否灵能。                    |                       |                    |
| `tech_alias -> list[UnitTypeId]                                                                                      | None`                    | 科技等价类型列表。             |                    |
| `unit_alias -> UnitTypeId                                                                                            | None`                    | 形态等价类型。               |                    |
| `can_attack -> bool`                                                                                                 | 是否具备攻击能力。                |                       |                    |
| `can_attack_both -> bool`                                                                                            | 是否可同时对地/对空。              |                       |                    |
| `can_attack_ground -> bool`                                                                                          | 是否可对地。                   |                       |                    |
| `ground_dps -> float`                                                                                                | 对地 DPS（不含升级修正）。          |                       |                    |
| `ground_range -> float`                                                                                              | 对地射程（不含升级修正）。            |                       |                    |
| `can_attack_air -> bool`                                                                                             | 是否可对空。                   |                       |                    |
| `air_dps -> float`                                                                                                   | 对空 DPS（不含升级修正）。          |                       |                    |
| `air_range -> float`                                                                                                 | 对空射程（不含升级修正）。            |                       |                    |
| `bonus_damage -> tuple[int, str]                                                                                     | None`                    | 伤害加成信息（数值 + 属性类型）。    |                    |
| `armor -> float`                                                                                                     | 护甲值（不含升级）。               |                       |                    |
| `sight_range -> float`                                                                                               | 视野范围。                    |                       |                    |
| `movement_speed -> float`                                                                                            | 基础移动速度（normal 速度标尺）。     |                       |                    |
| `real_speed -> float`                                                                                                | 计算后的实际速度（含可见修正）。         |                       |                    |
| `calculate_speed(upgrades=None) -> float`                                                                            | 按升级/菌毯/buff 计算移动速度。      |                       |                    |
| `distance_per_step -> float`                                                                                         | 单步可移动距离（与 game_step 相关）。 |                       |                    |
| `distance_to_weapon_ready -> float`                                                                                  | 武器冷却结束前理论可移动距离。          |                       |                    |
| `is_mineral_field -> bool`                                                                                           | 是否矿点单位。                  |                       |                    |
| `is_vespene_geyser -> bool`                                                                                          | 是否气井/气矿相关单位。             |                       |                    |
| `health -> float`                                                                                                    | 当前生命值。                   |                       |                    |
| `health_max -> float`                                                                                                | 最大生命值。                   |                       |                    |
| `health_percentage -> float`                                                                                         | 生命百分比。                   |                       |                    |
| `shield -> float`                                                                                                    | 当前护盾值。                   |                       |                    |
| `shield_max -> float`                                                                                                | 最大护盾值。                   |                       |                    |
| `shield_percentage -> float`                                                                                         | 护盾百分比。                   |                       |                    |
| `shield_health_percentage -> float`                                                                                  | 护盾+生命综合百分比（含建造进度）。       |                       |                    |
| `energy -> float`                                                                                                    | 当前能量。                    |                       |                    |
| `energy_max -> float`                                                                                                | 最大能量。                    |                       |                    |
| `energy_percentage -> float`                                                                                         | 能量百分比。                   |                       |                    |
| `age_in_frames -> int`                                                                                               | `Unit` 对象数据年龄（帧）。        |                       |                    |
| `age -> float`                                                                                                       | `Unit` 对象数据年龄（秒）。        |                       |                    |
| `is_memory -> bool`                                                                                                  | 是否为旧帧缓存对象。               |                       |                    |
| `is_snapshot -> bool`                                                                                                | 是否为迷雾快照。                 |                       |                    |
| `is_visible -> bool`                                                                                                 | 当前位置是否处于可见状态。            |                       |                    |
| `is_placeholder -> bool`                                                                                             | 是否占位符对象。                 |                       |                    |
| `alliance -> Alliance`                                                                                               | 阵营归属。                    |                       |                    |
| `is_mine -> bool`                                                                                                    | 是否我方单位。                  |                       |                    |
| `is_enemy -> bool`                                                                                                   | 是否敌方单位。                  |                       |                    |
| `owner_id -> int`                                                                                                    | 所有者玩家 ID。                |                       |                    |
| `position_tuple -> tuple[float, float]`                                                                              | 2D 坐标 tuple。             |                       |                    |
| `position -> Point2`                                                                                                 | 2D 坐标 `Point2`。          |                       |                    |
| `position3d -> Point3`                                                                                               | 3D 坐标。                   |                       |                    |
| `distance_to(p) -> float`                                                                                            | 到单位/点位的 2D 距离。           |                       |                    |
| `distance_to_squared(p) -> float`                                                                                    | 到单位/点位的 2D 平方距离（更快）。     |                       |                    |
| `target_in_range(target, bonus_distance=0) -> bool`                                                                  | 目标是否在当前攻击范围内（含半径修正）。     |                       |                    |
| `in_ability_cast_range(ability_id, target, bonus_distance=0) -> bool`                                                | 目标是否在技能施法距离内（不检查冷却/研发）。  |                       |                    |
| `calculate_damage_vs_target(target, ignore_armor=False, include_overkill_damage=True) -> tuple[float, float, float]` | 计算对目标单轮攻击结果：伤害、攻击间隔、射程。  |                       |                    |
| `calculate_dps_vs_target(target, ignore_armor=False, include_overkill_damage=True) -> float`                         | 计算对目标 DPS。               |                       |                    |
| `facing -> float`                                                                                                    | 朝向弧度值。                   |                       |                    |
| `is_facing(other_unit, angle_error=0.05) -> bool`                                                                    | 是否朝向目标单位方向。              |                       |                    |
| `footprint_radius -> float                                                                                           | None`                    | 建筑占地半径（部分类型为 `None`）。 |                    |
| `radius -> float`                                                                                                    | 单位半径。                    |                       |                    |
| `build_progress -> float`                                                                                            | 建造进度 `[0,1]`。            |                       |                    |
| `is_ready -> bool`                                                                                                   | 是否建造完成。                  |                       |                    |
| `cloak -> CloakState`                                                                                                | 隐形状态枚举值。                 |                       |                    |
| `is_cloaked -> bool`                                                                                                 | 是否隐形。                    |                       |                    |
| `is_revealed -> bool`                                                                                                | 是否被反隐。                   |                       |                    |
| `can_be_attacked -> bool`                                                                                            | 当前是否可被攻击。                |                       |                    |
| `buffs -> frozenset[BuffId]`                                                                                         | 当前 buff 集合。              |                       |                    |
| `is_carrying_minerals -> bool`                                                                                       | 是否携带矿。                   |                       |                    |
| `is_carrying_vespene -> bool`                                                                                        | 是否携带气。                   |                       |                    |
| `is_carrying_resource -> bool`                                                                                       | 是否携带任意资源。                |                       |                    |
| `detect_range -> float`                                                                                              | 侦测范围。                    |                       |                    |
| `is_detector -> bool`                                                                                                | 是否有效侦测单位（含完工/供能条件）。      |                       |                    |
| `radar_range -> float`                                                                                               | 雷达范围。                    |                       |                    |
| `is_selected -> bool`                                                                                                | 是否被选中。                   |                       |                    |
| `is_on_screen -> bool`                                                                                               | 是否在屏幕中。                  |                       |                    |
| `is_blip -> bool`                                                                                                    | 是否为感应塔 blip。             |                       |                    |
| `is_powered -> bool`                                                                                                 | 是否被供能。                   |                       |                    |
| `is_active -> bool`                                                                                                  | 是否处于活动状态（有进行中指令）。        |                       |                    |
| `mineral_contents -> int`                                                                                            | 剩余矿量。                    |                       |                    |
| `vespene_contents -> int`                                                                                            | 剩余气量。                    |                       |                    |
| `has_vespene -> bool`                                                                                                | 是否还有气可采。                 |                       |                    |
| `is_flying -> bool`                                                                                                  | 是否飞行（含引力束影响）。            |                       |                    |
| `is_burrowed -> bool`                                                                                                | 是否埋地。                    |                       |                    |
| `is_hallucination -> bool`                                                                                           | 是否幻象。                    |                       |                    |
| `attack_upgrade_level -> int`                                                                                        | 攻击升级等级。                  |                       |                    |
| `armor_upgrade_level -> int`                                                                                         | 护甲升级等级。                  |                       |                    |
| `shield_upgrade_level -> int`                                                                                        | 护盾升级等级。                  |                       |                    |
| `buff_duration_remain -> int`                                                                                        | buff 计时条剩余帧数。            |                       |                    |
| `buff_duration_max -> int`                                                                                           | buff 计时条总帧数。             |                       |                    |
| `orders -> list[UnitOrder]`                                                                                          | 当前指令队列（我方信息更完整）。         |                       |                    |
| `order_target -> int                                                                                                 | Point2                   | None`                 | 第一条指令目标（tag/点位/空）。 |
| `is_idle -> bool`                                                                                                    | 是否空闲（无指令）。               |                       |                    |
| `is_using_ability(abilities) -> bool`                                                                                | 是否正在使用给定技能（仅我方可靠）。       |                       |                    |
| `is_moving -> bool`                                                                                                  | 是否移动中。                   |                       |                    |
| `is_attacking -> bool`                                                                                               | 是否攻击中。                   |                       |                    |
| `is_patrolling -> bool`                                                                                              | 是否巡逻中。                   |                       |                    |
| `is_gathering -> bool`                                                                                               | 是否采集中。                   |                       |                    |
| `is_returning -> bool`                                                                                               | 是否回程交资源中。                |                       |                    |
| `is_collecting -> bool`                                                                                              | 是否处于采集流程（去采或回程）。         |                       |                    |
| `is_constructing_scv -> bool`                                                                                        | 是否为施工中的 SCV。             |                       |                    |
| `is_transforming -> bool`                                                                                            | 是否变形中。                   |                       |                    |
| `is_repairing -> bool`                                                                                               | 是否修理中。                   |                       |                    |
| `add_on_tag -> int`                                                                                                  | 挂件 tag（无则 0）。            |                       |                    |
| `has_add_on -> bool`                                                                                                 | 是否连接挂件。                  |                       |                    |
| `has_techlab -> bool`                                                                                                | 是否连接 Tech Lab。           |                       |                    |
| `has_reactor -> bool`                                                                                                | 是否连接 Reactor。            |                       |                    |
| `add_on_land_position -> Point2`                                                                                     | 若本单位是挂件，返回主建筑应落地的位置。     |                       |                    |
| `add_on_position -> Point2`                                                                                          | 若本单位可挂件，返回其挂件应在的位置。      |                       |                    |
| `passengers -> set[Unit]`                                                                                            | 载具/建筑内乘员集合。              |                       |                    |
| `passengers_tags -> set[int]`                                                                                        | 乘员 tag 集合。               |                       |                    |
| `cargo_used -> int`                                                                                                  | 已占用运输容量。                 |                       |                    |
| `has_cargo -> bool`                                                                                                  | 是否有载员。                   |                       |                    |
| `cargo_size -> int`                                                                                                  | 单位自身占用运输空间。              |                       |                    |
| `cargo_max -> int`                                                                                                   | 最大运输容量。                  |                       |                    |
| `cargo_left -> int`                                                                                                  | 剩余运输容量。                  |                       |                    |
| `assigned_harvesters -> int`                                                                                         | 当前分配工人数。                 |                       |                    |
| `ideal_harvesters -> int`                                                                                            | 理想工人数。                   |                       |                    |
| `surplus_harvesters -> int`                                                                                          | 工人盈亏（正=过饱和，负=欠饱和）。       |                       |                    |
| `weapon_cooldown -> float`                                                                                           | 武器冷却；不可攻击单位返回 `-1`。      |                       |                    |
| `weapon_ready -> bool`                                                                                               | 武器是否可立即开火。               |                       |                    |
| `engaged_target_tag -> int`                                                                                          | 引擎提供的交战目标 tag。           |                       |                    |
| `rally_targets -> list[RallyTarget]`                                                                                 | 建筑集结点队列。                 |                       |                    |
| `has_buff(buff) -> bool`                                                                                             | 是否拥有指定 buff。             |                       |                    |
|                                                                                                                      |                          |                       |                    |

## 问题1：SCV前往建造时，它的命令队列里会怎么变化，前往的途中是什么？建造时是什么？建造完成后又是什么？

• 在这套 API 里，SCV 建造相关的订单变化可以按这个时间线理解：

  1. 下达建造命令后

  - 通过 scv.build(...) 发单，本质是给 SCV 一个 AbilityId.TERRANBUILD_* 订单（见 unit.py:1269, constants.py:201）。
  - orders[0].ability.id 会是对应的 TERRANBUILD_xxx。
  - order_target 通常是建造点 Point2（普通建筑）或目标单位 tag（某些情况）（见 unit.py:1034）。

  2. 前往建造途中

    unit.py:1095）。
  - 这意味着不能只靠 is_moving 判定“是否在赶路”。

  3. 正在施工

  - 仍是 TERRANBUILD_* 类 ability。
  - 普通施工时 target 常是位置；“恢复施工”时 target 会是建筑 tag（代码里有明确注释，见 bot_ai.py:898,
    bot_ai_internal.py:467）。

  4. 建造完成后

  - 这个建造订单会消失。
  - 如果没有后续队列，通常变成 orders=[]、is_idle=True。
  - 如果你后续给了采集/移动命令，就会变成对应的 HARVEST_GATHER / MOVE 等。

  简化结论：

  - “前往途中”和“施工中”在订单 ability 上都可能是 TERRANBUILD_*；
  - 真正区分可结合 order_target 类型、与目标点距离、以及附近是否有未完成建筑一起判断。


› 所以我能否检查出某个SCV正在前往建造某个或某类建筑，并检查出它是在路上，还是已经开始建造了？


• 可以，能做到。

  结论先说：

  - 判断“是否在执行建造某类/某个建筑”可以看 scv.orders[0].ability.exact_id（或 order_target）。
  - 判断“在路上 vs 已开工”可以做，且项目里已经有现成思路：worker_en_route_to_build 就是专门统计“在路上未开工”的（见
    bot_ai.py:881, bot_ai_internal.py:457）。

  可用规则：

  1. 先判是否该建筑命令

  - ability = bot.game_data.units[unit_type.value].creation_ability.exact_id
  - scv.orders[0].ability.exact_id == ability

  2. 再判阶段

  - 在路上：该建造 order 存在，但 order.target 还不在“已出现的在建建筑(position/tag)”集合里。
  - 已开工：order.target 已对应到某个在建建筑的位置或 tag（含恢复施工）。

  补充：

  - scv.is_constructing_scv 只说明当前是 TERRANBUILD_* 类命令，不足以区分“路上/开工”（见 unit.py:1095,
    constants.py:201）。
  - 某一“类建筑”可用多个 UnitTypeId 映射成一组 creation_ability 做集合判断。