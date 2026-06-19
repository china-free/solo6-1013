"""章节操作模块 - 拆分、合并、重排、重命名"""

import copy
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Callable

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from .core import (
    EPUBContext,
    ChapterInfo,
    PendingChapter,
    _extract_title_from_html,
    _count_words,
    _extract_body_text,
)


@dataclass
class OperationPreview:
    """操作预览信息"""
    operation: str
    description: str
    changes: List[str]


# ========== 拆分功能 ==========

def split_chapter_by_heading(
    ctx: EPUBContext,
    chapter_index: int,
    heading_level: int = 2,
) -> Tuple[List[PendingChapter], OperationPreview]:
    """
    按标题层级拆分章节

    Args:
        ctx: EPUB 上下文
        chapter_index: 要拆分的章节索引 (对应 chapters 列表)
        heading_level: 标题层级 (1-6)

    Returns:
        (拆分后的章节列表, 预览信息)
    """
    chapter = ctx.chapters[chapter_index]
    file_path = chapter.file_path

    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    soup = BeautifulSoup(content, 'lxml')
    body = soup.find('body')
    if not body:
        return [], OperationPreview("split", f"章节 {chapter.title} 无 body 标签", [])

    heading_tag = f'h{heading_level}'
    headings = body.find_all(heading_tag)

    if len(headings) < 2:
        return [], OperationPreview(
            "split",
            f"章节 {chapter.title} 中 <{heading_tag}> 数量不足 (<{len(headings)}>)",
            []
        )

    pending_chapters: List[PendingChapter] = []
    changes: List[str] = []

    base_name = os.path.splitext(os.path.basename(chapter.file_name))[0]
    base_dir = os.path.dirname(chapter.file_name)

    headings_with_content = _split_body_by_headings(body, heading_level)

    for idx, (heading_elem, content_elements) in enumerate(headings_with_content):
        title = heading_elem.get_text(strip=True) if heading_elem else f"{chapter.title}_part{idx + 1}"
        part_num = idx + 1
        new_file_name = f"{base_name}_p{part_num:02d}.xhtml"
        if base_dir:
            new_file_name = f"{base_dir}/{new_file_name}"
        new_id = f"{chapter.id}_p{part_num:02d}"

        new_html = _build_html_from_parts(soup, heading_elem, content_elements, title)

        pending_chapters.append(PendingChapter(
            id=new_id,
            file_name=new_file_name,
            title=title,
            html_content=new_html,
            original_ids=[chapter.id],
            toc_level=chapter.toc_level,
        ))

        changes.append(f"  → 拆分出 [{part_num:2d}] {title} ({new_file_name})")

    preview = OperationPreview(
        operation="split",
        description=f"拆分章节 [{chapter.spine_position:3d}] {chapter.title} 为 {len(pending_chapters)} 个部分 (按 h{heading_level})",
        changes=changes,
    )

    return pending_chapters, preview


def _split_body_by_headings(body: Tag, heading_level: int) -> List[Tuple[Optional[Tag], List[Tag]]]:
    """将 body 按指定标题拆分成多个部分"""
    heading_tag = f'h{heading_level}'
    result: List[Tuple[Optional[Tag], List[Tag]]] = []

    current_heading: Optional[Tag] = None
    current_content: List[Tag] = []

    first_heading_found = False
    pre_heading_content: List[Tag] = []
    pending_prepend: List[Tag] = []

    for child in body.children:
        if isinstance(child, Tag):
            if child.name == heading_tag:
                if not first_heading_found:
                    pending_prepend = pre_heading_content
                    first_heading_found = True

                if current_heading is not None or current_content:
                    result.append((current_heading, current_content))
                current_heading = child
                current_content = pending_prepend
                pending_prepend = []
            else:
                if first_heading_found:
                    current_content.append(child)
                else:
                    pre_heading_content.append(child)
        else:
            if first_heading_found:
                current_content.append(child)
            else:
                pre_heading_content.append(child)

    if current_heading is not None or current_content:
        result.append((current_heading, current_content))
    elif not first_heading_found and pre_heading_content:
        result.append((None, pre_heading_content))

    final_result = []
    for h, c in result:
        meaningful = any(
            (isinstance(el, Tag) and el.get_text(strip=True)) or
            (not isinstance(el, Tag) and str(el).strip())
            for el in c
        )
        if h is not None or meaningful:
            final_result.append((h, c))

    return final_result


def _build_html_from_parts(original_soup: BeautifulSoup, heading: Optional[Tag], content_elements: List[Tag], title: str) -> str:
    """从拆分部分构建完整的 HTML 文档"""
    html = BeautifulSoup('<!DOCTYPE html>', 'lxml')

    original_html = original_soup.find('html')
    if original_html:
        html_tag = html.new_tag('html')
        for attr_name, attr_val in original_html.attrs.items():
            html_tag[attr_name] = attr_val
        html.append(html_tag)
    else:
        html_tag = html.new_tag('html')
        html.append(html_tag)

    original_head = original_soup.find('head')
    new_head = html.new_tag('head')
    if original_head:
        for child in original_head.children:
            if isinstance(child, Tag) and child.name == 'title':
                new_title = html.new_tag('title')
                new_title.string = title
                new_head.append(new_title)
            else:
                new_head.append(copy.copy(child))
    else:
        new_title = html.new_tag('title')
        new_title.string = title
        new_head.append(new_title)
    html_tag.append(new_head)

    new_body = html.new_tag('body')
    if heading is not None:
        new_body.append(copy.copy(heading))
    for elem in content_elements:
        new_body.append(copy.copy(elem))
    html_tag.append(new_body)

    return str(html)


def split_auto(ctx: EPUBContext, heading_level: int = 2, min_split_parts: int = 2) -> Tuple[List[Tuple[int, List[PendingChapter]]], List[OperationPreview]]:
    """
    自动遍历所有章节，按标题拆分多标题章节

    Returns:
        [(chapter_index, pending_chapters), ...], 预览列表
    """
    results: List[Tuple[int, List[PendingChapter]]] = []
    previews: List[OperationPreview] = []

    for idx, chapter in enumerate(ctx.chapters):
        file_path = chapter.file_path
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        soup = BeautifulSoup(content, 'lxml')
        body = soup.find('body')
        if body:
            headings = body.find_all(f'h{heading_level}')
            if len(headings) >= min_split_parts:
                pending, preview = split_chapter_by_heading(ctx, idx, heading_level)
                if pending:
                    results.append((idx, pending))
                    previews.append(preview)

    return results, previews


# ========== 合并功能 ==========

def merge_chapters(
    ctx: EPUBContext,
    indices: List[int],
    merged_title: Optional[str] = None,
    insert_separator: bool = True,
) -> Tuple[PendingChapter, OperationPreview]:
    """
    合并多个相邻章节

    Args:
        ctx: EPUB 上下文
        indices: 要合并的章节索引列表 (必须连续，且按顺序)
        merged_title: 合并后的标题，默认使用第一个章节的标题
        insert_separator: 是否在章节之间插入水平分隔线

    Returns:
        (合并后的章节, 预览信息)
    """
    if len(indices) < 2:
        raise ValueError("至少需要 2 个章节才能合并")

    sorted_indices = sorted(indices)
    for i in range(len(sorted_indices) - 1):
        if sorted_indices[i + 1] - sorted_indices[i] != 1:
            raise ValueError("合并的章节必须连续")

    chapters = [ctx.chapters[i] for i in sorted_indices]
    original_ids = [c.id for c in chapters]

    first_chapter = chapters[0]
    title = merged_title if merged_title else first_chapter.title

    base_name = os.path.splitext(os.path.basename(first_chapter.file_name))[0]
    base_dir = os.path.dirname(first_chapter.file_name)
    new_file_name = f"{base_name}_merged.xhtml"
    if base_dir:
        new_file_name = f"{base_dir}/{new_file_name}"
    new_id = f"{first_chapter.id}_merged"

    merged_html = _merge_html_contents(ctx, chapters, title, insert_separator)

    pending = PendingChapter(
        id=new_id,
        file_name=new_file_name,
        title=title,
        html_content=merged_html,
        original_ids=original_ids,
        toc_level=min(c.toc_level for c in chapters),
    )

    changes = [f"  ← 合并 {len(chapters)} 个章节:"]
    for c in chapters:
        changes.append(f"      [{c.spine_position:3d}] {c.title} ({c.word_count}字)")
    changes.append(f"  → 新标题: {title} (共 {pending.word_count}字)")

    preview = OperationPreview(
        operation="merge",
        description=f"合并 {len(chapters)} 个章节 → {title}",
        changes=changes,
    )

    return pending, preview


def _merge_html_contents(
    ctx: EPUBContext,
    chapters: List[ChapterInfo],
    title: str,
    insert_separator: bool,
) -> str:
    """合并多个章节的 HTML 内容"""
    first_path = chapters[0].file_path
    with open(first_path, 'r', encoding='utf-8', errors='replace') as f:
        first_content = f.read()
    first_soup = BeautifulSoup(first_content, 'lxml')

    html = BeautifulSoup('<!DOCTYPE html>', 'lxml')
    original_html = first_soup.find('html')
    html_tag = html.new_tag('html')
    if original_html:
        for attr_name, attr_val in original_html.attrs.items():
            html_tag[attr_name] = attr_val
    html.append(html_tag)

    new_head = html.new_tag('head')
    original_head = first_soup.find('head')
    if original_head:
        for child in original_head.children:
            if isinstance(child, Tag) and child.name == 'title':
                new_title = html.new_tag('title')
                new_title.string = title
                new_head.append(new_title)
            else:
                new_head.append(copy.copy(child))
    else:
        new_title = html.new_tag('title')
        new_title.string = title
        new_head.append(new_title)
    html_tag.append(new_head)

    new_body = html.new_tag('body')

    for idx, chapter in enumerate(chapters):
        chap_path = chapter.file_path
        with open(chap_path, 'r', encoding='utf-8', errors='replace') as f:
            chap_content = f.read()
        chap_soup = BeautifulSoup(chap_content, 'lxml')
        chap_body = chap_soup.find('body')

        if chap_body:
            if idx > 0 and insert_separator:
                hr = html.new_tag('hr')
                hr['class'] = 'chapter-separator'
                new_body.append(hr)
                br = html.new_tag('br')
                new_body.append(br)

            for child in chap_body.children:
                new_body.append(copy.copy(child))

    html_tag.append(new_body)
    return str(html)


def merge_small_chapters(
    ctx: EPUBContext,
    min_word_count: int = 1000,
) -> Tuple[List[List[PendingChapter]], List[OperationPreview]]:
    """
    自动合并小于指定字数的相邻章节

    Returns:
        (每组合并结果列表, 预览列表)
    """
    if len(ctx.chapters) < 2:
        return [], []

    merge_groups: List[List[int]] = []
    current_group: List[int] = []

    for idx, chapter in enumerate(ctx.chapters):
        if chapter.word_count < min_word_count:
            current_group.append(idx)
        else:
            if len(current_group) >= 2:
                merge_groups.append(current_group)
            elif len(current_group) == 1:
                if idx < len(ctx.chapters) - 1 and ctx.chapters[idx + 1].word_count < min_word_count:
                    current_group.append(idx)
                    continue
                merge_groups.append(current_group)
            current_group = []

    if len(current_group) >= 2:
        merge_groups.append(current_group)

    results: List[List[PendingChapter]] = []
    previews: List[OperationPreview] = []

    for group in merge_groups:
        pending, preview = merge_chapters(ctx, group)
        results.append([pending])
        previews.append(preview)

    return results, previews


# ========== 重排功能 ==========

def reorder_chapters(
    ctx: EPUBContext,
    new_order: List[int],
) -> Tuple[List[ChapterInfo], OperationPreview]:
    """
    重新排序章节

    Args:
        ctx: EPUB 上下文
        new_order: 新的章节索引顺序 (引用 ctx.chapters 的原始索引)

    Returns:
        (重新排序后的章节列表, 预览信息)
    """
    if len(new_order) != len(ctx.chapters):
        raise ValueError(f"新顺序长度 ({len(new_order)}) 与章节数 ({len(ctx.chapters)}) 不匹配")

    if set(new_order) != set(range(len(ctx.chapters))):
        missing = set(range(len(ctx.chapters))) - set(new_order)
        extra = set(new_order) - set(range(len(ctx.chapters)))
        msg_parts = []
        if missing:
            msg_parts.append(f"缺少索引: {sorted(missing)}")
        if extra:
            msg_parts.append(f"多余索引: {sorted(extra)}")
        raise ValueError("顺序索引不完整: " + "; ".join(msg_parts))

    new_chapters = [copy.copy(ctx.chapters[i]) for i in new_order]

    for new_pos, chap in enumerate(new_chapters):
        chap.index = new_pos
        chap.spine_position = new_pos

    changes = []
    for old_idx, new_idx in enumerate(new_order):
        old_chap = ctx.chapters[old_idx]
        new_chap_pos = new_order.index(old_idx)
        if old_idx != new_chap_pos:
            changes.append(
                f"  [{old_chap.spine_position:3d}] {old_chap.title[:30]:30s} → 位置 {new_chap_pos:3d}"
            )

    preview = OperationPreview(
        operation="reorder",
        description=f"重新排序 {len(ctx.chapters)} 个章节",
        changes=changes if changes else ["  (顺序未变化)"],
    )

    return new_chapters, preview


def reorder_by_title(
    ctx: EPUBContext,
    numeric: bool = True,
) -> Tuple[List[ChapterInfo], OperationPreview]:
    """
    按标题排序章节

    Args:
        ctx: EPUB 上下文
        numeric: 是否提取标题中的数字进行排序

    Returns:
        (重新排序后的章节列表, 预览信息)
    """
    def sort_key(chap: ChapterInfo) -> Tuple:
        title = chap.title
        if numeric:
            match = re.search(r'(\d+(?:\.\d+)?)', title)
            if match:
                try:
                    num = float(match.group(1))
                    return (0, num, title)
                except ValueError:
                    pass
        return (1, title)

    indexed = list(enumerate(ctx.chapters))
    indexed.sort(key=lambda x: sort_key(x[1]))
    new_order = [idx for idx, _ in indexed]

    return reorder_chapters(ctx, new_order)


# ========== 重命名功能 ==========

def rename_chapters(
    ctx: EPUBContext,
    indices: Optional[List[int]] = None,
    pattern: Optional[str] = None,
    replacement: str = "",
    add_prefix: Optional[str] = None,
    add_suffix: Optional[str] = None,
    add_numbering: Optional[str] = None,
    start_number: int = 1,
    number_width: int = 2,
) -> Tuple[List[ChapterInfo], OperationPreview]:
    """
    批量重命名章节标题

    Args:
        ctx: EPUB 上下文
        indices: 要重命名的章节索引，None 表示全部
        pattern: 正则表达式匹配模式
        replacement: 替换内容
        add_prefix: 添加前缀
        add_suffix: 添加后缀
        add_numbering: 编号格式，如 "第{num}章 "，"{num}" 将被替换为实际数字
        start_number: 起始编号
        number_width: 编号补零宽度

    Returns:
        (更新后的章节列表, 预览信息)
    """
    if indices is None:
        indices = list(range(len(ctx.chapters)))

    new_chapters = [copy.copy(c) for c in ctx.chapters]
    changes: List[str] = []

    num_counter = start_number

    for idx in indices:
        if idx < 0 or idx >= len(ctx.chapters):
            continue

        chap = new_chapters[idx]
        old_title = chap.title
        new_title = old_title

        if pattern:
            new_title = re.sub(pattern, replacement, new_title)

        if add_numbering:
            num_str = str(num_counter).zfill(number_width)
            prefix = add_numbering.replace("{num}", num_str)
            new_title = prefix + new_title
            num_counter += 1

        if add_prefix:
            new_title = add_prefix + new_title

        if add_suffix:
            new_title = new_title + add_suffix

        new_title = re.sub(r'\s+', ' ', new_title).strip()

        if new_title != old_title:
            changes.append(f"  [{chap.spine_position:3d}] {old_title[:40]:40s} → {new_title}")
            chap.title = new_title

    preview = OperationPreview(
        operation="rename",
        description=f"重命名 {len(indices)} 个章节标题",
        changes=changes if changes else ["  (无变化)"],
    )

    return new_chapters, preview
