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
) -> Tuple[List[List[int]], List[List[PendingChapter]], List[OperationPreview]]:
    """
    自动合并字数过少的章节。

    策略：
    1. 连续短章节（>=2个）整体合并
    2. 孤立短章节（被长章节包围的单个短章节）合并到字数更少的相邻章节
       （优先向后合并，除非前一个章节字数明显更少）

    Returns:
        (groups: 每组被合并的原始章节索引列表,
         pending_chapters_per_group: 每组对应的 PendingChapter 列表,
         previews: 预览列表)
    """
    if len(ctx.chapters) < 2:
        return [], [], []

    chapters = ctx.chapters
    n = len(chapters)
    is_short = [
        (not c.is_auxiliary and c.word_count < min_word_count)
        for c in chapters
    ]
    is_aux = [c.is_auxiliary for c in chapters]

    merge_groups: List[List[int]] = []
    consumed = [False] * n

    # Pass 1: 连续短章节 (>=2)
    i = 0
    while i < n:
        if is_short[i] and not consumed[i]:
            j = i
            while j < n and is_short[j]:
                j += 1
            run_len = j - i
            if run_len >= 2:
                group = list(range(i, j))
                merge_groups.append(group)
                for k in group:
                    consumed[k] = True
                i = j
                continue
        i += 1

    # Pass 2: 孤立短章节 - 合并到相邻章节（跳过辅助页）
    for idx in range(n):
        if not is_short[idx] or consumed[idx]:
            continue
        # 孤立短章节
        left_idx = idx - 1
        right_idx = idx + 1
        left_ok = (
            left_idx >= 0
            and not consumed[left_idx]
            and not is_aux[left_idx]
        )
        right_ok = (
            right_idx < n
            and not consumed[right_idx]
            and not is_aux[right_idx]
        )

        group: List[int] = []
        if left_ok and right_ok:
            # 优先合并到字数较少的一边；如果相等则向后合并
            left_wc = chapters[left_idx].word_count
            right_wc = chapters[right_idx].word_count
            if left_wc < right_wc and left_wc < min_word_count * 3:
                # 先看看左边组是否已经被确定
                left_group_idx = None
                for gi, g in enumerate(merge_groups):
                    if left_idx in g:
                        left_group_idx = gi
                        break
                if left_group_idx is not None:
                    # 加入左边已有组
                    merge_groups[left_group_idx].append(idx)
                    consumed[idx] = True
                    continue
                else:
                    group = [left_idx, idx]
            else:
                right_group_idx = None
                for gi, g in enumerate(merge_groups):
                    if right_idx in g:
                        right_group_idx = gi
                        break
                if right_group_idx is not None:
                    # 加入右边已有组（插入到组首）
                    merge_groups[right_group_idx].insert(0, idx)
                    consumed[idx] = True
                    continue
                else:
                    group = [idx, right_idx]
        elif left_ok:
            left_group_idx = None
            for gi, g in enumerate(merge_groups):
                if left_idx in g:
                    left_group_idx = gi
                    break
            if left_group_idx is not None:
                merge_groups[left_group_idx].append(idx)
                consumed[idx] = True
                continue
            group = [left_idx, idx]
        elif right_ok:
            right_group_idx = None
            for gi, g in enumerate(merge_groups):
                if right_idx in g:
                    right_group_idx = gi
                    break
            if right_group_idx is not None:
                merge_groups[right_group_idx].insert(0, idx)
                consumed[idx] = True
                continue
            group = [idx, right_idx]
        else:
            # 两边都不可用（只有一个章节的 EPUB 或都被消耗），跳过
            continue

        # 对 group 排序并标记
        group = sorted(set(group))
        merge_groups.append(group)
        for k in group:
            consumed[k] = True

    # 对每个组合并去重并排序
    cleaned_groups: List[List[int]] = []
    seen_groups = set()
    for g in merge_groups:
        g = sorted(set(g))
        if len(g) >= 2:
            key = tuple(g)
            if key not in seen_groups:
                seen_groups.add(key)
                cleaned_groups.append(g)

    results: List[List[PendingChapter]] = []
    previews: List[OperationPreview] = []

    for group in cleaned_groups:
        pending, preview = merge_chapters(ctx, group)
        results.append([pending])
        previews.append(preview)

    return cleaned_groups, results, previews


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


_CN_NUM_MAP = {
    '零': 0, '〇': 0, '○': 0, 'Ｏ': 0,
    '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
    '六': 6, '七': 7, '八': 8, '九': 9,
    '十': 10, '廿': 20, '卅': 30, '卌': 40,
    '百': 100, '千': 1000, '万': 10000, '亿': 100000000,
}


def _parse_chinese_number(s: str) -> Optional[float]:
    """将中文数字字符串解析为整数，失败返回 None"""
    s = s.strip()
    if not s:
        return None

    # 快速路径：纯阿拉伯数字
    if re.fullmatch(r'\d+(?:\.\d+)?', s):
        try:
            return float(s)
        except ValueError:
            return None

    total = 0
    current = 0
    last_unit = 0
    has_digit = False

    for ch in s:
        if ch not in _CN_NUM_MAP:
            return None
        val = _CN_NUM_MAP[ch]
        if val < 10:
            current = val
            has_digit = True
        elif val == 10:
            if current == 0:
                current = 1
            total += current * val
            current = 0
            last_unit = val
            has_digit = True
        elif val in (100, 1000):
            if current == 0:
                current = 1
            total += current * val
            current = 0
            last_unit = val
            has_digit = True
        elif val >= 10000:
            if current == 0 and total == 0:
                current = 1
            total = (total + current) * val
            current = 0
            last_unit = val
            has_digit = True

    if not has_digit:
        return None

    total += current
    return float(total)


def _extract_any_number(text: str) -> Optional[float]:
    """从标题中提取任意数字（阿拉伯或中文）"""
    if not text:
        return None

    # 1. 阿拉伯数字（含小数）
    m = re.search(r'(\d+(?:\.\d+)?)', text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            pass

    # 2. 常见格式：第X章 / 第X节 / 第X回 / 卷X / X 章
    patterns = [
        r'第\s*([零〇○Ｏ一二两三四五六七八九十廿卅卌百千万亿\d.]+)\s*[章回节卷部集篇]',
        r'[卷部集篇]\s*([零〇○Ｏ一二两三四五六七八九十廿卅卌百千万亿\d.]+)',
        r'([零〇○Ｏ一二两三四五六七八九十廿卅卌百千万亿]{1,8})\s*[章回节卷部集篇]',
        r'^([零〇○Ｏ一二两三四五六七八九十廿卅卌百千万亿\d.]+)\b',
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            num = _parse_chinese_number(m.group(1))
            if num is not None:
                return num

    # 3. 全部中文数字尝试
    cn_run = re.search(r'[零〇○Ｏ一二两三四五六七八九十廿卅卌百千万亿]{2,}', text)
    if cn_run:
        num = _parse_chinese_number(cn_run.group(0))
        if num is not None:
            return num

    return None


def _normalized_title_sort_key(text: str) -> str:
    """去除前后缀噪声后的标题文本"""
    t = text.strip()
    t = re.sub(r'^(第[^\s]{0,6}[章回节卷部集篇]\s*)', '', t)
    t = re.sub(r'^[卷部集篇][^\s]{0,6}\s*', '', t)
    t = re.sub(r'^[\d一二两三四五六七八九十百千万零〇○Ｏ\.\- ]+[、\.\s]+', '', t)
    return t.strip()


def reorder_by_title(
    ctx: EPUBContext,
    numeric: bool = True,
) -> Tuple[List[ChapterInfo], OperationPreview]:
    """
    按标题排序章节

    Args:
        ctx: EPUB 上下文
        numeric: 是否提取标题中的数字进行排序（阿拉伯数字 + 中文数字）

    Returns:
        (重新排序后的章节列表, 预览信息)
    """
    def sort_key(item: Tuple[int, ChapterInfo]) -> Tuple:
        idx, chap = item
        title = chap.title
        if numeric:
            num = _extract_any_number(title)
            if num is not None:
                return (0, num, _normalized_title_sort_key(title), idx)
        return (1, _normalized_title_sort_key(title), title, idx)

    indexed = list(enumerate(ctx.chapters))
    indexed.sort(key=sort_key)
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
