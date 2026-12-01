from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, selectinload

from ..auth import get_current_user, scope_filter
from ..database import get_db
from ..models import (
    Character,
    Idea,
    Production,
    ProductionCharacter,
    PublishAccount,
    PublishStat,
    User,
)
from .publish_stats import summary as publish_summary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

TREND_DAYS = 14


def _latest(video: Production):
    if not video.stats:
        return None
    return sorted(video.stats, key=lambda s: s.recorded_at or datetime.min)[-1]


def _collect(db: Session, model, user: User, scope: str = "all"):
    q = db.query(model)
    return scope_filter(q, model, user, scope).all()


def _trend_frame():
    """近 14 天日期轴（由远到近）与日期 → 下标映射。"""
    today = datetime.now().date()
    dates = [today - timedelta(days=i) for i in range(TREND_DAYS - 1, -1, -1)]
    return dates, {d.strftime("%m-%d"): i for i, d in enumerate(dates)}


def _bucket(trend, dt, index):
    if not dt:
        return None
    return index.get(dt.strftime("%m-%d"))


@router.get("")
def summary(
    scope: str = "all",
    account_key: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # 惰性自动流转：排期时间到的「已排期」创意进「制作中」
    try:
        from .ideas import _promote_due_ideas
        _promote_due_ideas(db)
    except Exception:
        pass
    ideas = _collect(db, Idea, user, scope)
    productions = scope_filter(
        db.query(Production).options(selectinload(Production.stats)), Production, user, scope
    ).all()
    all_assets = _collect(db, Character, user, scope)
    # 三类资产共用 characters 表，分别统计
    characters = [c for c in all_assets if (c.asset_type or "character") == "character"]
    scene_assets = [c for c in all_assets if c.asset_type == "scene"]
    costume_assets = [c for c in all_assets if c.asset_type == "costume"]

    idea_counts = {"未使用": 0, "已排期": 0, "制作中": 0, "待发布": 0, "已完成": 0}
    idea_backup = 0
    # 内部状态沿用制作三态：制作中 / 待发布 / 已完成；兼容历史「已发布」
    prod_counts = {"制作中": 0, "待发布": 0, "已完成": 0, "已发布": 0}
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    mine_productions = 0
    mine_published = 0
    mine_plays = 0

    for idea in ideas:
        idea_counts[idea.status] = idea_counts.get(idea.status, 0) + 1
        if idea.is_backup:
            idea_backup += 1

    for v in productions:
        prod_counts[v.status] = prod_counts.get(v.status, 0) + 1
        latest = _latest(v)
        if v.owner_id == user.id:
            mine_productions += 1
            if v.status in ("已发布", "已完成"):
                mine_published += 1
            if latest:
                mine_plays += latest.plays or 0

    # 人物使用排行（按绑定的制作记录数）
    usage = {}
    for link in db.query(ProductionCharacter).all():
        usage[link.character_id] = usage.get(link.character_id, 0) + 1
    char_rows = [
        {
            "id": c.id,
            "name": c.name,
            "production_count": usage.get(c.id, 0),
            "image_count": len(c.images),
        }
        for c in characters
    ]
    char_rows.sort(key=lambda x: x["production_count"], reverse=True)

    # 平台分布
    platform_counts = {}
    for v in productions:
        key = v.platform or "未标注"
        platform_counts[key] = platform_counts.get(key, 0) + 1

    # ---- 首页两条主线：制作排期趋势 / 账号发布数据趋势 ----
    trend_dates, trend_index = _trend_frame()
    schedule_trend = [
        {"date": d.strftime("%m-%d"), "planned": 0, "completed": 0, "published": 0}
        for d in trend_dates
    ]
    publish_trend = [
        {"date": d.strftime("%m-%d"), "plays": 0, "likes": 0, "count": 0}
        for d in trend_dates
    ]
    for idea in ideas:
        if not idea.planned_at:
            continue
        idx = _bucket(schedule_trend, idea.planned_at, trend_index)
        if idx is not None:
            schedule_trend[idx]["planned"] += 1
    for v in productions:
        for field, key in (("completed_at", "completed"), ("published_at", "published")):
            idx = _bucket(schedule_trend, getattr(v, field, None), trend_index)
            if idx is not None:
                schedule_trend[idx][key] += 1

    # 发布数据统一复用「数据中心」汇总口径：
    # - 同时纳入制作记录的最新快照与抖音采集行（此前首页只统计前者，漏掉全部采集数据）；
    # - 账号列表以「我的账号」中已添加的账号为基准，未录入作品的账号也动态展示；
    # - 隐藏/删除记录不计入 KPI，与数据中心保持一致。
    # account_key 形如 "id:3" / "name:账号名"，与数据中心下拉选择一致；为空表示全部账号。
    stats = publish_summary(scope=scope, account_key=account_key or "", db=db, user=user)
    totals = stats.get("total") or {}
    plays_total = int(totals.get("plays") or 0)
    likes_total = int(totals.get("likes") or 0)
    comments_total = int(totals.get("comments") or 0)
    shares_total = int(totals.get("shares") or 0)
    published_this_month = 0

    # 账号表现：以汇总返回的账号分组为准，按累计播放排序，空数据账号也保留
    ranking = []
    for group in stats.get("accounts") or []:
        if not group.get("name"):
            continue
        recorded = int(group.get("plays") or 0) + int(group.get("likes") or 0) + int(group.get("count") or 0)
        if recorded <= 0 and not group.get("is_registered"):
            continue
        ranking.append(
            {
                "key": group.get("key") or "",
                "name": group.get("name"),
                "avatar": group.get("avatar") or "",
                "plays": int(group.get("plays") or 0),
                "likes": int(group.get("likes") or 0),
                "count": int(group.get("count") or 0),
                "followers": int(group.get("followers") or 0),
                "is_registered": bool(group.get("is_registered")),
            }
        )
    ranking.sort(key=lambda x: x["plays"], reverse=True)
    # 账号下拉只列「我的账号」中已添加的账号；排行榜本身不截断，
    # 由前端固定展示前 N 条 + 弹窗查看全部，避免卡片随账号增加无限拉长。
    account_options = [
        {
            "key": g.get("key") or "",
            "name": g.get("name") or "",
            "avatar": g.get("avatar") or "",
        }
        for g in (stats.get("accounts") or [])
        if g.get("is_registered") and g.get("name")
    ]

    # 趋势图：按数据中心同一批正常记录的发布时间分桶，避免与 KPI 总量口径打架
    for item in stats.get("items") or []:
        if item.get("data_status") not in (None, "正常"):
            continue
        published_at = item.get("published_at")
        if published_at and published_at >= month_start:
            published_this_month += 1
        idx = _bucket(publish_trend, published_at, trend_index)
        if idx is not None:
            publish_trend[idx]["plays"] += int(item.get("plays") or 0)
            publish_trend[idx]["likes"] += int(item.get("likes") or 0)
            publish_trend[idx]["count"] += 1

    user_rows = db.query(User).all()
    user_names = {u.id: u.nickname or u.username for u in user_rows}
    user_colors = {u.id: u.tag_color for u in user_rows}

    upcoming = sorted(
        [i for i in ideas if i.status in ("已排期", "制作中")],
        key=lambda i: i.planned_at or i.created_at or datetime.max,
    )[:5]
    upcoming_ideas = [
        {
            "id": i.id,
            "title": i.title or "未命名创意",
            "status": i.status,
            "priority": i.priority or 2,
            "date": i.planned_at.strftime("%m-%d") if i.planned_at else "待定",
            "owner": user_names.get(i.creator_id) or user_names.get(i.owner_id) or "未指定",
            "owner_color": user_colors.get(i.creator_id) or user_colors.get(i.owner_id) or "",
            "cover": i.cover or "",
        }
        for i in upcoming
    ]

    return {
        "idea_total": len(ideas),
        "idea_unused": idea_counts["未使用"],
        "idea_scheduled": idea_counts["已排期"],  # 前端展示为「已排期」
        "idea_backup": idea_backup,  # 备选标记数量
        "idea_counts": idea_counts,
        "schedule_total": idea_counts["已排期"] + idea_counts["制作中"],
        "schedule_pending": idea_counts["已排期"],
        "schedule_in_progress": idea_counts["制作中"],
        "schedule_done": idea_counts["待发布"] + idea_counts["已完成"],
        "production_total": len(productions),
        "production_making": prod_counts["制作中"],
        # 待发布单独统计，不含「废弃」（废弃是独立状态，不计入待发布）
        "production_pending_release": prod_counts["待发布"],
        "production_done": prod_counts["待发布"] + prod_counts["已完成"],
        "production_published": prod_counts["已完成"] + prod_counts["已发布"],
        "character_total": len(characters),
        "asset_total": len(all_assets),
        "scene_total": len(scene_assets),
        "costume_total": len(costume_assets),
        "plays_total": plays_total,
        "likes_total": likes_total,
        "comments_total": comments_total,
        "shares_total": shares_total,
        "published_this_month": published_this_month,
        "production_counts": prod_counts,
        "platform_counts": platform_counts,
        "schedule_trend": schedule_trend,
        "publish_trend": publish_trend,
        "account_key": account_key or "",
        "account_options": account_options,
        "account_ranking": ranking,
        "upcoming_ideas": upcoming_ideas,
        "top_characters": [c for c in char_rows if c["production_count"]][:10],
        "mine": {
            "schedule_total": sum(1 for i in ideas if i.owner_id == user.id and i.status in ("已排期", "制作中")),
            "production_total": mine_productions,
            "published_total": mine_published,
            "plays_total": mine_plays,
        },
    }


@router.get("/creation-card")
def creation_card(
    creator_key: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """创作任务统计卡专用轻量接口：按创作者过滤欢迎条 / 视频制作排期模块。

    仅 statistics 创作任务使用创意的 creator_id（缺省回退 owner_id）与制作记录的 owner_id，
    与账号发布数据完全隔离；切换创作者不触发整页 /dashboard 请求。
    """
    try:
        from .ideas import _promote_due_ideas
        _promote_due_ideas(db)
    except Exception:
        pass

    ideas_all = _collect(db, Idea, user, "all")
    productions_all = _collect(db, Production, user, "all")

    user_rows = db.query(User).filter(User.is_active.is_(True)).all()
    user_names = {u.id: u.nickname or u.username for u in user_rows}
    user_colors = {u.id: u.tag_color for u in user_rows}
    relevant_ids = set()
    for i in ideas_all:
        if i.creator_id:
            relevant_ids.add(i.creator_id)
        if i.owner_id:
            relevant_ids.add(i.owner_id)
    for v in productions_all:
        if v.owner_id:
            relevant_ids.add(v.owner_id)
    creator_options = [
        {
            "key": f"id:{u.id}",
            "name": u.nickname or u.username,
            "avatar": u.avatar or "",
            "color": u.tag_color or "",
        }
        for u in sorted(user_rows, key=lambda x: x.id)
        if u.module_role == "production" or u.id in relevant_ids
    ]

    is_all = not creator_key or creator_key == "__all__"
    creator_id = None
    if not is_all and creator_key.startswith("id:"):
        try:
            creator_id = int(creator_key.split(":", 1)[1])
        except ValueError:
            creator_id = None
    if creator_id is not None and not any(c["key"] == creator_key for c in creator_options):
        legacy = db.query(User).get(creator_id)
        if legacy:
            creator_options.insert(
                0,
                {
                    "key": f"id:{legacy.id}",
                    "name": legacy.nickname or legacy.username,
                    "avatar": legacy.avatar or "",
                    "color": legacy.tag_color or "",
                },
            )

    ideas = (
        ideas_all
        if is_all
        else [
            i
            for i in ideas_all
            if i.creator_id == creator_id or (i.creator_id is None and i.owner_id == creator_id)
        ]
    )
    productions = (
        productions_all
        if is_all
        else [v for v in productions_all if v.owner_id == creator_id]
    )

    idea_counts = {"未使用": 0, "已排期": 0, "制作中": 0, "待发布": 0, "已完成": 0}
    for i in ideas:
        idea_counts[i.status] = idea_counts.get(i.status, 0) + 1
    prod_counts = {"制作中": 0, "待发布": 0, "已完成": 0, "已发布": 0, "废弃": 0}
    for v in productions:
        prod_counts[v.status] = prod_counts.get(v.status, 0) + 1

    trend_dates, trend_index = _trend_frame()
    schedule_trend = [
        {"date": d.strftime("%m-%d"), "planned": 0, "completed": 0, "published": 0}
        for d in trend_dates
    ]
    for i in ideas:
        idx = _bucket(schedule_trend, i.planned_at, trend_index)
        if idx is not None:
            schedule_trend[idx]["planned"] += 1
    for v in productions:
        for field, key in (("completed_at", "completed"), ("published_at", "published")):
            idx = _bucket(schedule_trend, getattr(v, field, None), trend_index)
            if idx is not None:
                schedule_trend[idx][key] += 1

    upcoming = sorted(
        [i for i in ideas if i.status in ("已排期", "制作中")],
        key=lambda i: i.planned_at or i.created_at or datetime.max,
    )[:5]
    upcoming_ideas = [
        {
            "id": i.id,
            "title": i.title or "未命名创意",
            "status": i.status,
            "priority": i.priority or 2,
            "date": i.planned_at.strftime("%m-%d") if i.planned_at else "待定",
            "owner": user_names.get(i.creator_id) or user_names.get(i.owner_id) or "未指定",
            "owner_color": user_colors.get(i.creator_id) or user_colors.get(i.owner_id) or "",
            "cover": i.cover or "",
        }
        for i in upcoming
    ]

    published = prod_counts["已完成"] + prod_counts["已发布"]
    hero = {
        "idea_unused": idea_counts["未使用"],
        "schedule_pending": idea_counts["已排期"],
        "production_making": prod_counts["制作中"],
        "production_total": len(productions),
        "production_published": published,
        "is_all": is_all,
    }

    return {
        "creator_key": "" if is_all else creator_key,
        "is_all": is_all,
        "creators": creator_options,
        "hero": hero,
        "schedule_pending": idea_counts["已排期"],
        "production_making": prod_counts["制作中"],
        "production_pending_release": prod_counts["待发布"],
        "production_published": published,
        "schedule_trend": schedule_trend,
        "upcoming_ideas": upcoming_ideas,
    }


@router.get("/publish-card")
def publish_card(
    scope: str = "all",
    account_key: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """账号视频发布数据专用轻量接口：按「全部账号 / 单账号」返回 KPI / 趋势 / 账号排行。

    只统计与账号绑定的发布数据，不包含创作任务；切换账号时前端只调本接口。
    """
    accounts = sorted(_collect(db, PublishAccount, user, scope), key=lambda a: a.id)
    account_options = [
        {"key": f"id:{a.id}", "name": a.name or "", "avatar": a.avatar or ""}
        for a in accounts
        if a.name
    ]
    is_all = not account_key or account_key == "__all__"
    current_key = "" if is_all else account_key
    stats = publish_summary(scope=scope, account_key=current_key, db=db, user=user)
    group = next((g for g in stats.get("accounts") or [] if g.get("key") == current_key), None)
    totals = stats.get("total") or {}
    if is_all:
        # 全部账号：作品数 / 粉丝数汇总，头像留空由前端展示汇总图标
        registered = [g for g in stats.get("accounts") or [] if g.get("is_registered")]
        summary_group = {
            "name": f"{len(registered)} 个账号",
            "avatar": "",
            "count": sum(int(g.get("count") or 0) for g in registered),
            "followers": sum(int(g.get("followers") or 0) for g in registered),
        }
        group = summary_group

    # 账号表现 TOP：publish_summary 的账号分组始终是全量数据（不受 account_key 过滤影响）
    ranking = []
    for g in stats.get("accounts") or []:
        if not g.get("name"):
            continue
        recorded = int(g.get("plays") or 0) + int(g.get("likes") or 0) + int(g.get("count") or 0)
        if recorded <= 0 and not g.get("is_registered"):
            continue
        ranking.append(
            {
                "key": g.get("key") or "",
                "name": g.get("name"),
                "avatar": g.get("avatar") or "",
                "plays": int(g.get("plays") or 0),
                "likes": int(g.get("likes") or 0),
                "count": int(g.get("count") or 0),
                "followers": int(g.get("followers") or 0),
                "is_registered": bool(g.get("is_registered")),
            }
        )
    ranking.sort(key=lambda x: x["plays"], reverse=True)

    trend_dates, trend_index = _trend_frame()
    publish_trend = [
        {"date": d.strftime("%m-%d"), "plays": 0, "likes": 0, "count": 0}
        for d in trend_dates
    ]
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    published_this_month = 0
    for item in stats.get("items") or []:
        if item.get("data_status") not in (None, "正常"):
            continue
        published_at = item.get("published_at")
        if published_at and published_at >= month_start:
            published_this_month += 1
        idx = _bucket(publish_trend, published_at, trend_index)
        if idx is not None:
            publish_trend[idx]["plays"] += int(item.get("plays") or 0)
            publish_trend[idx]["likes"] += int(item.get("likes") or 0)
            publish_trend[idx]["count"] += 1

    # 发布完成率只由账号筛选决定：制作记录按 publish_account_id 归属账号。
    # 与创作者筛选无关，避免创作任务的筛选影响该指标。
    account_id = None
    if not is_all and current_key.startswith("id:"):
        try:
            account_id = int(current_key.split(":", 1)[1])
        except ValueError:
            account_id = None
    account_productions = _collect(db, Production, user, scope)
    if account_id is not None:
        account_productions = [v for v in account_productions if v.publish_account_id == account_id]
    production_total = len(account_productions)
    production_published = sum(
        1 for v in account_productions if v.status in ("已完成", "已发布")
    )
    flow_rate = round(production_published / production_total * 100) if production_total else 0

    return {
        "account_key": current_key,
        "is_all": is_all,
        "flow_rate": flow_rate,
        "production_total": production_total,
        "production_published": production_published,
        "name": group.get("name") if group else "",
        "avatar": group.get("avatar") if group else "",
        "works": int(group.get("count") or 0) if group else 0,
        "followers": int(group.get("followers") or 0) if group else 0,
        "plays_total": int(totals.get("plays") or 0),
        "likes_total": int(totals.get("likes") or 0),
        "comments_total": int(totals.get("comments") or 0),
        "collects_total": int(totals.get("collects") or 0),
        "shares_total": int(totals.get("shares") or 0),
        "published_this_month": published_this_month,
        "publish_trend": publish_trend,
        "snapshot_count": sum(int(x["count"]) for x in publish_trend),
        "accounts": account_options,
        "account_ranking": ranking,
    }
