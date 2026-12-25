"""Biliup's creator collections. Expose selected fields only, never raw platform responses."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from .bilibili import BiliError, SeasonTarget

router = APIRouter(prefix="/api/biliup/seasons")
CHANGED = "合集或小节已变化，请刷新后重新选择。"
UNCERTAIN = "无法确认合集是否已更新，请刷新核对后再操作。"
VID = r"^(BV[0-9A-Za-z]{10}|av[1-9][0-9]{0,18})$"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    uid: PositiveInt
    section_id: PositiveInt


class Add(Selection):
    action: Literal["add"]
    vids: list[Annotated[str, Field(pattern=VID)]] = Field(min_length=1, max_length=50)


class Remove(Selection):
    action: Literal["remove"]
    episode_id: PositiveInt


class Sort(Selection):
    action: Literal["sort"]
    previous: list[PositiveInt] = Field(min_length=2)
    order: list[PositiveInt] = Field(min_length=2)


def identifier(item):
    value = item["id"]
    if type(value) is not int or value <= 0:
        raise ValueError
    return value


def header(data, uid):
    season = data["season"]
    if season.get("mid", uid) != uid:
        raise BiliError("合集不属于当前账号，请重新核对 UID。")
    return {"id": identifier(season), "title": season.get("title") or "未命名合集"}


def section_info(section, sid):
    if section.get("seasonId") not in (None, sid):
        raise BiliError(CHANGED)
    return {"id": identifier(section), "title": section.get("title") or "正片"}


def example_titles(item, season, section):
    """Use only the few examples in season list, without fetching individual libraries."""
    result = []
    for ep in item.get("part_episodes") or []:
        if (
            not isinstance(ep, dict)
            or ep.get("seasonId") != season["id"]
            or ep.get("sectionId") != section["id"]
        ):
            continue
        if ep.get("archiveState") != 0 or ep.get("state") != 0:
            continue
        title = ep.get("archiveTitle") or ep.get("title") or ep.get("videoTitle")
        if isinstance(title, str) and title.strip() and title.strip()[:120] not in result:
            result.append(title.strip()[:120])
        if len(result) == 3:
            break
    return result


async def catalog(cli, uid, *, examples=False):
    cli.require_uid(uid)
    data = await cli.runtime.command("season", "list")
    result = []
    try:
        for item in data:
            season = header(item, uid)
            season["sections"] = [
                {**section_info(s, season["id"]), "count": s.get("epCount")}
                for s in item["sections"]["sections"]
            ]
            if examples:
                for section in season["sections"]:
                    section["examples"] = example_titles(item, season, section)
            result.append(season)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise BiliError("无法读取合集列表，请检查 biliup 版本。") from None
    return result


def episode_info(item, sid, section_id):
    if item.get("sectionId", section_id) != section_id or item.get("seasonId", sid) != sid:
        raise BiliError(CHANGED)
    aid = item["aid"]
    if type(aid) is not int or aid <= 0:
        raise ValueError
    bv = item.get("bvid") or ""
    return {
        "id": identifier(item),
        "aid": aid,
        "bvid": bv if re.fullmatch(r"BV[0-9A-Za-z]{10}", bv) else "",
        "title": item.get("title") or item.get("archiveTitle") or f"av{aid}",
    }


async def detail(cli, uid, sid):
    cli.require_uid(uid)
    data = await cli.runtime.command("season", "sections", sid, seconds=120)
    try:
        season = header(data, uid)
        if season["id"] != sid:
            raise BiliError(CHANGED)
        sections = []
        for row in data["sections"]:
            section = section_info(row["section"], sid)
            episodes = [episode_info(e, sid, section["id"]) for e in row["episodes"]]
            if len({e["id"] for e in episodes}) != len(episodes):
                raise BiliError(CHANGED)
            sections.append({**section, "episodes": episodes})
        return {**season, "sections": sections}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise BiliError("无法读取合集稿件，请刷新后重试。") from None


def find_section(season, section_id):
    for section in season["sections"]:
        if section["id"] == section_id:
            return section
    raise BiliError(CHANGED)


def match_target(season, section, target):
    if season["title"] != target.title or section["title"] != target.section_title:
        raise BiliError(CHANGED)


async def validate_target(cli, uid, target: SeasonTarget):
    if target.uid != uid:
        raise BiliError("草稿中的合集属于其他账号，请重新选择。")
    for season in await catalog(cli, uid):
        if season["id"] == target.season_id:
            match_target(season, find_section(season, target.section_id), target)
            return
    raise BiliError(CHANGED)


def video_ids(episodes):
    return {vid for e in episodes for vid in (e["bvid"], f"av{e['aid']}") if vid}


async def edit(cli, sid, change, *, target=None):
    """Serialize with login and upload. Re-read current membership before and after a write."""
    cli.available()
    async with cli.lock:
        await cli.check()
        before = await detail(cli, change.uid, sid)
        section = find_section(before, change.section_id)
        episodes = section["episodes"]
        current = [e["id"] for e in episodes]
        if target:
            match_target(before, section, target)
        if isinstance(change, Add):
            if len(set(change.vids)) != len(change.vids):
                raise BiliError("请去掉重复的稿件号。")
            if video_ids(episodes).intersection(change.vids):
                if target:  # Single-video retry after submission, already present.
                    return before
                raise BiliError("稿件已在此小节中，请勿重复加入。")
            args = ["season", "add", section["id"]]
            for vid in change.vids:
                args.extend(["--vid", vid])
        elif isinstance(change, Remove):
            if change.episode_id not in current:
                raise BiliError(CHANGED)
            args = ["--yes", "season", "remove", change.episode_id]
        else:
            if current != change.previous or sorted(current) != sorted(change.order):
                raise BiliError("小节稿件或顺序已变化，请刷新后重新排序。")
            if current == change.order:
                return before
            args = ["season", "sort", section["id"], *change.order, "--season-id", sid]
        try:
            await cli.runtime.command(*args, write=True, seconds=120)
            after = await detail(cli, change.uid, sid)
            latest = find_section(after, change.section_id)["episodes"]
            ids = [e["id"] for e in latest]
            if isinstance(change, Add):
                valid = video_ids(latest).issuperset(change.vids)
            elif isinstance(change, Remove):
                valid = change.episode_id not in ids
            else:
                valid = ids == change.order
            if valid:
                return after
        except BiliError:
            pass
        raise BiliError(UNCERTAIN)


@router.post("/catalog")
async def list_seasons(request: Request, uid: PositiveInt):
    cli = request.app.state.queue.publisher.biliup
    try:
        cli.available()
        async with cli.lock:
            return await catalog(cli, uid)
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/{sid}")
async def get_season(request: Request, sid: PositiveInt, uid: PositiveInt):
    cli = request.app.state.queue.publisher.biliup
    try:
        cli.available()
        async with cli.lock:
            return await detail(cli, uid, sid)
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/{sid}/edit")
async def change_season(
    request: Request,
    sid: PositiveInt,
    change: Annotated[Add | Remove | Sort, Field(discriminator="action")],
):
    try:
        return await edit(request.app.state.queue.publisher.biliup, sid, change)
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None
