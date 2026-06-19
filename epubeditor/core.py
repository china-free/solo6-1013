"""EPUB 核心处理模块 - 解包、打包、章节信息提取"""

import os
import re
import shutil
import tempfile
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Dict, Tuple
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


@dataclass
class ChapterInfo:
    """章节信息"""
    index: int
    id: str
    file_name: str
    title: str
    word_count: int
    spine_position: int
    toc_level: int = 1
    toc_parent: Optional[str] = None
    file_path: str = ""
    is_auxiliary: bool = False

    def __str__(self) -> str:
        flag = " [辅]" if self.is_auxiliary else ""
        return f"[{self.spine_position:3d}] {self.id:15s} | {self.title}{flag} ({self.word_count}字)"


@dataclass
class PendingChapter:
    """待写入的章节（拆分/合并后尚未写入文件）"""
    id: str
    file_name: str
    title: str
    html_content: str
    original_ids: List[str]
    toc_level: int = 1

    @property
    def word_count(self) -> int:
        return _count_words(_extract_body_text(self.html_content))


@dataclass
class EPUBContext:
    """EPUB 上下文 - 包含解包后 EPUB 的所有关键信息"""
    epub_path: str
    work_dir: str
    opf_path: str
    ncx_path: Optional[str]
    root_dir: str
    chapters: List[ChapterInfo] = field(default_factory=list)
    opf_ns: Dict[str, str] = field(default_factory=dict)

    @property
    def opf_dir(self) -> str:
        return os.path.dirname(self.opf_path)


def _count_words(text: str) -> int:
    """统计文本字数，中文按字符，英文按单词"""
    if not text:
        return 0
    chinese_chars = re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]', text)
    english_words = re.findall(r'[a-zA-Z]+', text)
    return len(chinese_chars) + len(english_words)


def _extract_title_from_html(html_content: str, file_name: str) -> str:
    """从 HTML 内容中提取标题"""
    soup = BeautifulSoup(html_content, 'lxml')
    title_tag = soup.find(['title'])
    if title_tag and title_tag.get_text(strip=True):
        return title_tag.get_text(strip=True)
    for level in range(1, 7):
        h_tag = soup.find(f'h{level}')
        if h_tag and h_tag.get_text(strip=True):
            return h_tag.get_text(strip=True)
    return os.path.splitext(os.path.basename(file_name))[0]


def _extract_body_text(html_content: str) -> str:
    """从 HTML 中提取正文纯文本"""
    soup = BeautifulSoup(html_content, 'lxml')
    body = soup.find('body')
    if body:
        return body.get_text(separator=' ', strip=True)
    return soup.get_text(separator=' ', strip=True)


def unpack_epub(epub_path: str, work_dir: Optional[str] = None) -> EPUBContext:
    """
    解包 EPUB 文件到临时目录

    Args:
        epub_path: EPUB 文件路径
        work_dir: 指定工作目录，默认创建临时目录

    Returns:
        EPUBContext 上下文对象
    """
    epub_path = os.path.abspath(epub_path)
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB 文件不存在: {epub_path}")

    if work_dir is None:
        work_dir = tempfile.mkdtemp(prefix="epub_edit_")
    else:
        work_dir = os.path.abspath(work_dir)
        os.makedirs(work_dir, exist_ok=True)

    with zipfile.ZipFile(epub_path, 'r') as zf:
        zf.extractall(work_dir)

    container_xml = os.path.join(work_dir, 'META-INF', 'container.xml')
    if not os.path.exists(container_xml):
        raise ValueError(f"无效的 EPUB 文件，缺少 META-INF/container.xml")

    ns = {'c': 'urn:oasis:names:tc:opendocument:xmlns:container'}
    tree = ET.parse(container_xml)
    rootfiles = tree.findall('.//c:rootfile', ns)
    if not rootfiles:
        raise ValueError("container.xml 中未找到 rootfile")

    opf_path = os.path.join(work_dir, rootfiles[0].get('full-path'))
    root_dir = os.path.dirname(opf_path)

    opf_ns = {
        'opf': 'http://www.idpf.org/2007/opf',
        'dc': 'http://purl.org/dc/elements/1.1/',
    }

    ctx = EPUBContext(
        epub_path=epub_path,
        work_dir=work_dir,
        opf_path=opf_path,
        ncx_path=None,
        root_dir=root_dir,
        opf_ns=opf_ns,
    )

    ncx_path = _find_ncx_path(ctx)
    ctx.ncx_path = ncx_path
    ctx.chapters = _load_chapters(ctx)

    return ctx


def _find_ncx_path(ctx: EPUBContext) -> Optional[str]:
    """从 OPF 中查找 NCX 文件路径"""
    tree = ET.parse(ctx.opf_path)
    root = tree.getroot()
    ns = ctx.opf_ns

    manifest = root.find('opf:manifest', ns)
    if manifest is not None:
        for item in manifest.findall('opf:item', ns):
            if item.get('media-type') == 'application/x-dtbncx+xml':
                href = item.get('href', '')
                return os.path.normpath(os.path.join(ctx.opf_dir, href))

    for item in manifest.findall('opf:item', ns) if manifest is not None else []:
        href = item.get('href', '')
        if href.endswith('.ncx'):
            return os.path.normpath(os.path.join(ctx.opf_dir, href))

    return None


def _is_auxiliary_chapter(item_id: str, href: str, title: str, toc_level: int) -> bool:
    """
    启发式判断是否为辅助页（封面/版权/目录/附录/索引等辅助页，而非正文）

    判断规则：
    1. id 或文件名包含明显的辅助页关键词: cover/titlepage/copyright/dedication/foreword/preface/introduction/toc/nav/appendix/colophon/index/epub/nav/前言/序/目录/版权/扉页/封面/附录/后记/索引）
    2. 标题包含辅助关键词
    """
    lname = os.path.basename(href).lower()
    lid = item_id.lower()
    ltitle = title.lower()

    aux_keywords = (
        'cover', 'titlepage', 'copyright', 'dedication', 'foreword',
        'preface', 'prologue', 'toc', 'nav', 'appendix', 'colophon',
        'index', 'glossary', 'bibliography', 'about', 'halftitle',
        'imprint', 'acknowledgment', '后序',
    )
    aux_title_keywords_cn = (
        '封面', '扉页', '版权', '目录', '前言', '序言', '序章', '楔子',
        '后记', '附录', '索引', '参考文献', '致谢', '导读', '凡例',
        '内容简介', '作者简介', '出版说明',
    )

    for kw in aux_keywords:
        if kw in lname or kw in lid:
            return True
    for kw in aux_title_keywords_cn:
        if kw in title:
            return True

    if re.match(r'^(第?[零〇○Ｏ\s]*[序楔]|序言?|前言|引论|绪论|导读)', title):
        return True
    if re.match(r'^(附录|后记|跋|索引|参考文献|尾记|结语|尾声)', title):
        return True

    return False


def _load_chapters(ctx: EPUBContext) -> List[ChapterInfo]:
    """加载所有章节信息"""
    chapters: List[ChapterInfo] = []

    tree = ET.parse(ctx.opf_path)
    root = tree.getroot()
    ns = ctx.opf_ns

    manifest_elem = root.find('opf:manifest', ns)
    spine_elem = root.find('opf:spine', ns)

    manifest: Dict[str, Tuple[str, str]] = {}
    if manifest_elem is not None:
        for item in manifest_elem.findall('opf:item', ns):
            item_id = item.get('id', '')
            href = item.get('href', '')
            media_type = item.get('media-type', '')
            manifest[item_id] = (href, media_type)

    toc_map: Dict[str, Tuple[str, int]] = {}
    if ctx.ncx_path and os.path.exists(ctx.ncx_path):
        toc_map = _parse_ncx(ctx.ncx_path)

    spine_items = []
    if spine_elem is not None:
        for idx, itemref in enumerate(spine_elem.findall('opf:itemref', ns)):
            item_id = itemref.get('idref', '')
            if item_id in manifest:
                spine_items.append((idx, item_id))

    ncx_hrefs_in_toc = set(toc_map.keys())

    for spine_pos, item_id in spine_items:
        href, media_type = manifest[item_id]
        if media_type not in ('application/xhtml+xml', 'text/html'):
            continue

        file_path = os.path.normpath(os.path.join(ctx.opf_dir, href))
        if not os.path.exists(file_path):
            continue

        try:
            with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
        except Exception:
            with open(file_path, 'r', encoding='gbk', errors='replace') as f:
                content = f.read()

        toc_title, toc_level = toc_map.get(href, (None, 1))
        title = toc_title if toc_title else _extract_title_from_html(content, href)
        word_count = _count_words(_extract_body_text(content))

        is_aux = _is_auxiliary_chapter(item_id, href, title, toc_level)

        chapter = ChapterInfo(
            index=len(chapters),
            id=item_id,
            file_name=href,
            title=title,
            word_count=word_count,
            spine_position=spine_pos,
            toc_level=toc_level,
            file_path=file_path,
            is_auxiliary=is_aux,
        )
        chapters.append(chapter)

    return chapters


def _parse_ncx(ncx_path: str) -> Dict[str, Tuple[str, int]]:
    """解析 NCX 文件，返回 href -> (title, level) 映射"""
    result: Dict[str, Tuple[str, int]] = {}
    ncx_ns = {'n': 'http://www.daisy.org/z3986/2005/ncx/'}

    try:
        tree = ET.parse(ncx_path)
        root = tree.getroot()
        nav_map = root.find('n:navMap', ncx_ns)
        if nav_map is not None:
            _parse_nav_points(nav_map, ncx_ns, result, level=1)
    except ET.ParseError:
        pass

    return result


def _parse_nav_points(parent: ET.Element, ns: Dict, result: Dict[str, Tuple[str, int]], level: int):
    """递归解析 navPoint"""
    for nav_point in parent.findall('n:navPoint', ns):
        nav_label = nav_point.find('n:navLabel/n:text', ns)
        content = nav_point.find('n:content', ns)

        title = nav_label.text.strip() if nav_label is not None and nav_label.text else None
        src = content.get('src', '') if content is not None else ''

        src = src.split('#')[0] if '#' in src else src

        if src and title and src not in result:
            result[src] = (title, level)

        _parse_nav_points(nav_point, ns, result, level + 1)


def cleanup_work_dir(ctx: EPUBContext):
    """清理临时工作目录"""
    if ctx.work_dir and os.path.exists(ctx.work_dir) and ctx.work_dir.startswith(tempfile.gettempdir()):
        shutil.rmtree(ctx.work_dir, ignore_errors=True)
