# bot_ai.py 接口速查（操作 + 统计）

说明：只整理 `bot_ai.py` 中对外可直接调用的操作接口与统计/查询接口；事件回调（`on_*`）不在本表内。

## 操作接口（会发出指令）

| 接口                                                                                                             | 简短说明                                                                                             |
| -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `expand_now(building=None, max_distance=10, location=None) -> None`                                            | 执行扩张：不传 `building` 时按种族自动选主基地类型，不传 `location` 时自动找下一个可扩张点，然后内部调用 `build` 建造；无返回值。                |
| `distribute_workers(resource_ratio=2) -> None`                                                                 | 自动重分配工人到矿/气，按当前矿气比例偏好补矿或补气；会直接下发 `gather` 指令；无返回值。                                               |
| `build(building, near, max_distance=20, build_worker=None, random_alternative=True, placement_step=2) -> bool` | 建筑建造总入口：会自动检查资源、自动寻址（`find_placement`）、自动选建造工人（未传 `build_worker` 时）；气矿建筑会走 `build_gas`；返回是否成功下单。 |
| `train(unit_type, amount=1, closest_to=None, train_only_idle_buildings=True) -> int`                           | 批量训练单位：自动检查科技/资源/人口并筛选可训练建筑；可按 `closest_to` 就近训练；返回本次成功训练数量。                                     |
| `research(upgrade_type) -> bool`                                                                               | 发起升级研究：自动检查资源、前置科技、建筑是否可用（就绪/空闲/神族供能）；返回是否成功开始研究。                                                |
| `chat_send(message, team_only=False) -> None`                                                                  | 发送聊天消息到 SC2 客户端；`team_only=True` 时仅队友可见；无返回值。                                                    |

## 统计/查询接口（不直接下发指令）

| 接口 | 简短说明 |
| --- | --- |
| `time -> float` | 当前游戏秒数（按 faster 速度换算）。 |
| `time_formatted -> str` | 当前游戏时间字符串，格式 `MM:SS`。 |
| `step_time -> tuple[float, float, float, float]` | 每步耗时统计（毫秒）：最小、平均、最大、最近一次。 |
| `alert(alert_code) -> bool` | 检查本帧是否触发指定系统告警。 |
| `start_location -> Point2` | 我方出生点（通常取第一个主基地位置）。 |
| `enemy_start_locations -> list[Point2]` | 敌方可能出生点列表。 |
| `main_base_ramp -> Ramp` | 主矿最近主坡道对象（缓存属性）。 |
| `expansion_locations_list -> list[Point2]` | 扩张点坐标列表（每帧缓存）。 |
| `expansion_locations_dict -> dict[Point2, Units]` | 扩张点到资源群的映射（较慢）。 |
| `units_created -> Counter[UnitTypeId]` | 已创建单位/建筑计数器（变形单位统计有已知偏差）。 |
| `get_available_abilities(units, ignore_resource_requirements=False) -> list[list[AbilityId]]` | 查询单位当前可用技能（主要检查冷却/能量/研发），返回每个单位的可用技能列表。 |
| `get_next_expansion() -> Point2 | None` | 按路径距离找最近可用扩张点；找不到返回 `None`。 |
| `owned_expansions -> dict[Point2, Unit]` | 已占扩张点映射（扩张点 -> 我方城镇大厅）。 |
| `calculate_supply_cost(unit_type) -> float` | 计算“新增”人口占用（考虑变形/双狗等特殊规则）。 |
| `can_feed(unit_type) -> bool` | 是否有足够空余人口生产该单位。 |
| `calculate_unit_value(unit_type) -> Cost` | 查询单位“总价值”（API 记分价值，不一定等于变形增量成本）。 |
| `calculate_cost(item_id) -> Cost` | 查询实际花费（支持单位/升级/技能；对变形和少数特殊单位做了修正）。 |
| `can_afford(item_id, check_supply_cost=True) -> bool` | 是否支付得起（矿/气，且可选是否检查人口）。 |
| `can_cast(unit, ability_id, target=None, only_check_energy_and_cooldown=False, cached_abilities_of_unit=None) -> bool` | 判断单位能否施法：可只查能量和冷却，或连同目标类型/距离一起检查。 |
| `select_build_worker(pos, force=False) -> Unit | None` | 选择建造工人：优先附近可用工人；`force=True` 时可强制返回一个候选，否则可能返回 `None`。 |
| `can_place_single(building, position) -> bool` | 检查单点是否可放置建筑。 |
| `can_place(building, positions) -> list[bool]` | 批量检查多个位置是否可放置，返回逐点布尔结果。 |
| `find_placement(building, near, max_distance=20, random_alternative=True, placement_step=2, addon_place=False) -> Point2 | None` | 以 `near` 为中心搜索可放置点；可随机或最近优先；找不到返回 `None`。 |
| `already_pending_upgrade(upgrade_type) -> float` | 升级进度查询：`0` 未开始，`0~1` 研发中，`1` 完成。 |
| `structure_type_build_progress(structure_type) -> float` | 指定建筑类型最高建造进度（含等价形态）。 |
| `tech_requirement_progress(structure_type) -> float` | 指定建筑科技前置进度（`1` 表示前置满足）。 |
| `already_pending(unit_type_or_upgrade) -> float` | 查询“已在路上/队列中/建造中”的数量或进度（含工人前往建造等情况）。 |
| `worker_en_route_to_build(unit_type) -> float` | 正在赶去建造该建筑的工人数。 |
| `structures_without_construction_SCVs -> Units` | 返回无 SCV 施工且进度停滞的 Terran 在建建筑集合。 |
| `in_map_bounds(pos) -> bool` | 点是否在地图可玩区域内。 |
| `get_terrain_height(pos) -> int` | 读取地形高度图值（整数）。 |
| `get_terrain_z_height(pos) -> float` | 读取地形 z 高度（浮点，便于空间高度判断）。 |
| `in_placement_grid(pos) -> bool` | 该格点是否可放置建筑。 |
| `in_pathing_grid(pos) -> bool` | 地面单位是否可通过该格点。 |
| `is_visible(pos) -> bool` | 该格点当前是否在我方视野内。 |
| `has_creep(pos) -> bool` | 该格点是否有菌毯。 |
