"""EPUB 打包模块 - 应用变更并重新生成 EPUB"""

import copy
import os
import re
import shutil
import tempfile
import warnings
import zipfile
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from xml.etree import ElementTree as ET
from xml.dom import minidom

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


def apply_pending_chapters(
    ctx: EPUBContext,
    pending_replacements: Dict[int, List[PendingChapter]],
) -> List[ChapterInfo]:
    """
    应用拆分/合并等操作，将 PendingChapter 写入文件系统

    Args:
        ctx: EPUB 上下文
        pending_replacements: {original_chapter_index: [PendingChapter, ...]}
            原始章节索引 -> 替换后的 PendingChapter 列表。
            原始索引删除用 None 或空列表表示。
            未出现在 dict 中的章节保持不变。

    Returns:
        新的章节信息列表
    """
    new_chapter_list: List[ChapterInfo] = []
    written_files: Dict[str, str] = {}

    for idx, orig_chapter in enumerate(ctx.chapters):
        if idx in pending_replacements:
            replacements = pending_replacements[idx]
            for p_idx, pending in enumerate(replacements):
                abs_path = os.path.normpath(os.path.join(ctx.opf_dir, pending.file_name))
                os.makedirs(os.path.dirname(abs_path), exist_ok=True)

                with open(abs_path, 'w', encoding='utf-8') as f:
                    f.write(pending.html_content)

                new_chapter = ChapterInfo(
                    index=len(new_chapter_list),
                    id=pending.id,
                    file_name=pending.file_name,
                    title=pending.title,
                    word_count=pending.word_count,
                    spine_position=len(new_chapter_list),
                    toc_level=pending.toc_level,
                    file_path=abs_path,
                )
                new_chapter_list.append(new_chapter)
                written_files[pending.file_name] = pending.id
        else:
            orig_chapter = copy.copy(orig_chapter)
            orig_chapter.index = len(new_chapter_list)
            orig_chapter.spine_position = len(new_chapter_list)
            new_chapter_list.append(orig_chapter)

    return new_chapter_list


def update_chapter_titles(ctx: EPUBContext, chapters: List[ChapterInfo]) -> List[ChapterInfo]:
    """
    将章节标题写回到 HTML 文件的 <title> 和首个标题标签中
    """
    for chap in chapters:
        if not chap.file_path or not os.path.exists(chap.file_path):
            continue

        try:
            with open(chap.file_path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
        except Exception:
            continue

        soup = BeautifulSoup(content, 'lxml')
        modified = False

        title_tag = soup.find('title')
        if title_tag and title_tag.get_text(strip=True) != chap.title:
            title_tag.string = chap.title
            modified = True

        first_h = None
        for level in range(1, 7):
            h = soup.find(f'h{level}')
            if h:
                first_h = h
                break

        if first_h and first_h.get_text(strip=True) != chap.title:
            # 仅当看起来是默认标题时才替换
            current = first_h.get_text(strip=True)
            if re.match(r'^(Chapter|第|卷|篇)', chap.title) or current == os.path.splitext(os.path.basename(chap.file_name))[0]:
                first_h.string = chap.title
                modified = True

        if modified:
            with open(chap.file_path, 'w', encoding='utf-8') as f:
                f.write(str(soup))

    return chapters


def update_opf(ctx: EPUBContext, chapters: List[ChapterInfo]) -> None:
    """
    更新 content.opf 文件：manifest, spine

    策略：仅替换原始 spine 中属于正文（ctx.chapters）的 xhtml 条目，
    保留封面、版权页、目录导航页等非正文中的 xhtml 文件及对应 spine 顺序。
    """
    ET.register_namespace('', 'http://www.idpf.org/2007/opf')
    ET.register_namespace('dc', 'http://purl.org/dc/elements/1.1/')
    ET.register_namespace('opf', 'http://www.idpf.org/2007/opf')

    opf_ns = 'http://www.idpf.org/2007/opf'

    tree = ET.parse(ctx.opf_path)
    root = tree.getroot()

    def strip_ns(tag: str) -> str:
        if '}' in tag:
            return tag.split('}', 1)[1]
        return tag

    manifest = None
    spine = None

    for child in root:
        tag_name = strip_ns(child.tag)
        if tag_name == 'manifest':
            manifest = child
        elif tag_name == 'spine':
            spine = child

    if manifest is None:
        manifest = ET.SubElement(root, f'{{{opf_ns}}}manifest')
    if spine is None:
        spine = ET.SubElement(root, f'{{{opf_ns}}}spine')
        spine.set('toc', 'ncx')

    original_chapter_ids = {c.id for c in ctx.chapters}

    manifest_items_by_id: Dict[str, ET.Element] = {}
    manifest_non_chapter_items: List[ET.Element] = []
    for item in list(manifest):
        tag_name = strip_ns(item.tag)
        if tag_name == 'item':
            item_id = item.get('id', '')
            if item_id in original_chapter_ids:
                manifest.remove(item)
            else:
                manifest_items_by_id[item_id] = item
                manifest_non_chapter_items.append(item)

    spine_itemrefs_before: List[ET.Element] = []
    spine_itemrefs_after: List[ET.Element] = []
    spine_seen_first_chapter = False
    spine_seen_last_chapter = False
    all_spine_refs = list(spine)

    original_chapter_ids_set = original_chapter_ids
    chapter_id_positions = {}
    for pos, c in enumerate(ctx.chapters):
        chapter_id_positions[c.id] = pos
    first_chapter_id = ctx.chapters[0].id if ctx.chapters else None
    last_chapter_id = ctx.chapters[-1].id if ctx.chapters else None

    first_chapter_spine_idx = None
    last_chapter_spine_idx = None
    for si, itemref in enumerate(all_spine_refs):
        if strip_ns(itemref.tag) != 'itemref':
            continue
        idref = itemref.get('idref', '')
        if idref in original_chapter_ids_set:
            if first_chapter_spine_idx is None:
                first_chapter_spine_idx = si
            last_chapter_spine_idx = si

    for si, itemref in enumerate(all_spine_refs):
        if strip_ns(itemref.tag) != 'itemref':
            continue
        idref = itemref.get('idref', '')
        if idref in original_chapter_ids_set:
            spine_seen_first_chapter = True
            spine_seen_last_chapter = (si == last_chapter_spine_idx)
            spine.remove(itemref)
        else:
            if not spine_seen_first_chapter:
                spine_itemrefs_before.append(itemref)
                spine.remove(itemref)
            elif spine_seen_last_chapter or last_chapter_spine_idx is None:
                spine_itemrefs_after.append(itemref)
                spine.remove(itemref)

    for itemref in list(spine):
        if strip_ns(itemref.tag) == 'itemref':
            spine.remove(itemref)

    existing_ids = set(manifest_items_by_id.keys())
    used_ids = set(existing_ids)
    for chap in chapters:
        clean_id = re.sub(r'[^a-zA-Z0-9_.-]', '_', chap.id)
        if clean_id in used_ids:
            counter = 1
            while f"{clean_id}_{counter}" in used_ids:
                counter += 1
            clean_id = f"{clean_id}_{counter}"
        chap.id = clean_id
        used_ids.add(clean_id)

        item = ET.SubElement(manifest, f'{{{opf_ns}}}item')
        item.set('id', chap.id)
        item.set('href', chap.file_name.replace('\\', '/'))
        item.set('media-type', 'application/xhtml+xml')

    for itemref in spine_itemrefs_before:
        spine.append(itemref)
    for chap in chapters:
        itemref = ET.SubElement(spine, f'{{{opf_ns}}}itemref')
        itemref.set('idref', chap.id)
    for itemref in spine_itemrefs_after:
        spine.append(itemref)

    _prettify_xml(root)
    tree.write(ctx.opf_path, encoding='utf-8', xml_declaration=True)


def update_ncx(ctx: EPUBContext, chapters: List[ChapterInfo]) -> None:
    """
    更新 toc.ncx 文件
    """
    if not ctx.ncx_path or not os.path.exists(ctx.ncx_path):
        return

    ncx_ns = 'http://www.daisy.org/z3986/2005/ncx/'
    ET.register_namespace('', ncx_ns)

    try:
        tree = ET.parse(ctx.ncx_path)
    except ET.ParseError:
        return

    root = tree.getroot()

    def strip_ns(tag: str) -> str:
        if '}' in tag:
            return tag.split('}', 1)[1]
        return tag

    nav_map = None
    for child in root:
        if strip_ns(child.tag) == 'navMap':
            nav_map = child
            break

    if nav_map is None:
        nav_map = ET.SubElement(root, f'{{{ncx_ns}}}navMap')

    for child in list(nav_map):
        nav_map.remove(child)

    play_order = 1
    for chap in chapters:
        nav_point = ET.SubElement(nav_map, f'{{{ncx_ns}}}navPoint')
        nav_point.set('id', f'navPoint-{play_order}')
        nav_point.set('playOrder', str(play_order))

        nav_label = ET.SubElement(nav_point, f'{{{ncx_ns}}}navLabel')
        nav_text = ET.SubElement(nav_label, f'{{{ncx_ns}}}text')
        nav_text.text = chap.title

        content_elem = ET.SubElement(nav_point, f'{{{ncx_ns}}}content')
        content_elem.set('src', chap.file_name.replace('\\', '/'))

        play_order += 1

    _prettify_xml(root)
    tree.write(ctx.ncx_path, encoding='utf-8', xml_declaration=True)


def _prettify_xml(elem: ET.Element) -> None:
    """美化 XML 格式"""
    rough_string = ET.tostring(elem, encoding='utf-8')
    try:
        reparsed = minidom.parseString(rough_string)
        pretty = reparsed.toprettyxml(indent="  ", encoding='utf-8').decode('utf-8')
        lines = [line for line in pretty.split('\n') if line.strip()]
        new_rough = '\n'.join(lines).encode('utf-8')
        new_tree = ET.fromstring(new_rough)
        elem[:] = new_tree[:]
        for k, v in new_tree.attrib.items():
            elem.set(k, v)
    except Exception:
        pass


def repack_epub(ctx: EPUBContext, output_path: str) -> None:
    """
    将工作目录重新打包为 EPUB 文件

    Args:
        ctx: EPUB 上下文
        output_path: 输出 EPUB 文件路径
    """
    output_path = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        mimetype_path = os.path.join(ctx.work_dir, 'mimetype')
        if os.path.exists(mimetype_path):
            zf.write(mimetype_path, 'mimetype', compress_type=zipfile.ZIP_STORED)

        for root, dirs, files in os.walk(ctx.work_dir):
            for file_name in files:
                if file_name == 'mimetype':
                    continue
                abs_path = os.path.join(root, file_name)
                rel_path = os.path.relpath(abs_path, ctx.work_dir)
                rel_path = rel_path.replace('\\', '/')
                zf.write(abs_path, rel_path)


def apply_and_pack(
    ctx: EPUBContext,
    pending_replacements: Dict[int, List[PendingChapter]],
    new_chapter_order: Optional[List[ChapterInfo]] = None,
    renamed_chapters: Optional[List[ChapterInfo]] = None,
    output_path: Optional[str] = None,
) -> str:
    """
    一键应用所有变更并打包

    Args:
        ctx: EPUB 上下文
        pending_replacements: 拆分/合并替换映射
        new_chapter_order: 重新排序后的章节列表
        renamed_chapters: 重命名后的章节列表
        output_path: 输出路径，默认自动生成

    Returns:
        输出文件路径
    """
    if output_path is None:
        orig_path = ctx.epub_path
        name, ext = os.path.splitext(orig_path)
        output_path = f"{name}_edited{ext}"

    chapters = apply_pending_chapters(ctx, pending_replacements)

    if renamed_chapters is not None:
        id_to_new_title = {c.id: c.title for c in renamed_chapters}
        for chap in chapters:
            if chap.id in id_to_new_title:
                chap.title = id_to_new_title[chap.id]
            else:
                for rc in renamed_chapters:
                    for orig_id in getattr(rc, 'original_ids', []):
                        if orig_id == chap.id:
                            chap.title = rc.title
                            break

    if new_chapter_order is not None:
        new_order_ids = []
        for nc in new_chapter_order:
            if hasattr(nc, 'original_ids') and nc.original_ids:
                new_order_ids.extend(nc.original_ids)
            else:
                new_order_ids.append(nc.id)

        def sort_key(c: ChapterInfo) -> int:
            try:
                return new_order_ids.index(c.id)
            except ValueError:
                return len(new_order_ids) + c.index

        chapters.sort(key=sort_key)
        for i, c in enumerate(chapters):
            c.index = i
            c.spine_position = i

    update_chapter_titles(ctx, chapters)
    update_opf(ctx, chapters)
    update_ncx(ctx, chapters)
    repack_epub(ctx, output_path)

    return output_path
