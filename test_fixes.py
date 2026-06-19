"""针对三个修复点的专门测试"""

import os
import sys
import tempfile
import zipfile
from xml.etree import ElementTree as ET

import run_tests as test_helper


def create_epub_with_front_matter(tmp_dir: str) -> str:
    """创建一个带有封面、版权页、正文、附录的测试 EPUB"""
    work_dir = tempfile.mkdtemp(prefix="epub_fm_")

    os.makedirs(os.path.join(work_dir, "META-INF"), exist_ok=True)
    os.makedirs(os.path.join(work_dir, "OEBPS"), exist_ok=True)

    with open(os.path.join(work_dir, "mimetype"), "w", encoding="utf-8") as f:
        f.write("application/epub+zip")

    container_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>'''
    with open(os.path.join(work_dir, "META-INF", "container.xml"), "w", encoding="utf-8") as f:
        f.write(container_xml)

    def mk_xhtml(title, body_text, fname):
        html = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">
<head><title>{title}</title><meta charset="utf-8"/></head>
<body>
<h1>{title}</h1>
<p>{body_text}</p>
</body>
</html>'''
        path = os.path.join(work_dir, "OEBPS", fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)

    # 封面（非正文，应该被保留）
    mk_xhtml("封面", "这是封面页的内容", "cover.xhtml")
    # 版权页（非正文，应该被保留）
    mk_xhtml("版权页", "版权所有 侵权必究", "copyright.xhtml")
    # 正文章节（有孤立短章节）
    mk_xhtml("第一章 开端", "很长很长的正文内容，" * 100, "ch01.xhtml")
    mk_xhtml("第二章 短章", "短", "ch02.xhtml")  # 孤立短章节
    mk_xhtml("第三章 发展", "中等长度的正文段落，" * 50, "ch03.xhtml")
    mk_xhtml("第四章 另一个短", "超短", "ch04.xhtml")  # 又一个孤立短章节
    mk_xhtml("第五章 高潮", "非常长的结局章节，" * 150, "ch05.xhtml")
    # 附录（非正文，应该被保留）
    mk_xhtml("附录 后记", "这是后记内容", "appendix.xhtml")

    spine_order = [
        ("cover", "cover.xhtml"),
        ("copyright", "copyright.xhtml"),
        ("ch01", "ch01.xhtml"),
        ("ch02", "ch02.xhtml"),
        ("ch03", "ch03.xhtml"),
        ("ch04", "ch04.xhtml"),
        ("ch05", "ch05.xhtml"),
        ("appendix", "appendix.xhtml"),
    ]
    # OPF 中把 ch01-ch05 视为正文，cover/copyright/appendix 视为非正文辅助页
    # _load_chapters 会把所有 spine 中 xhtml 都算作章节，所以在这个测试里我们要手动创建章节列表更严格

    opf_items = ""
    opf_itemrefs = ""
    for ch_id, ch_file in spine_order:
        opf_items += f'    <item id="{ch_id}" href="{ch_file}" media-type="application/xhtml+xml"/>\n'
        opf_itemrefs += f'    <itemref idref="{ch_id}"/>\n'
    opf_items += '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'

    opf_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<package version="2.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>带前后面衬页的测试书</dc:title>
    <dc:identifier id="BookId">test-fm-001</dc:identifier>
    <dc:creator>测试</dc:creator>
    <dc:language>zh-CN</dc:language>
  </metadata>
  <manifest>
{opf_items}
  </manifest>
  <spine toc="ncx">
{opf_itemrefs}
  </spine>
</package>'''

    with open(os.path.join(work_dir, "OEBPS", "content.opf"), "w", encoding="utf-8") as f:
        f.write(opf_xml)

    nav_points = ""
    for idx, (ch_id, ch_file) in enumerate(spine_order, 1):
        title = {
            "cover": "封面", "copyright": "版权页",
            "ch01": "第一章 开端", "ch02": "第二章 短章",
            "ch03": "第三章 发展", "ch04": "第四章 另一个短",
            "ch05": "第五章 高潮", "appendix": "附录 后记",
        }[ch_id]
        nav_points += f'''    <navPoint id="navPoint-{idx}" playOrder="{idx}">
      <navLabel><text>{title}</text></navLabel>
      <content src="{ch_file}"/>
    </navPoint>
'''
    ncx_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="test-fm-001"/></head>
  <docTitle><text>带前后面衬页的测试书</text></docTitle>
  <navMap>{nav_points}</navMap>
</ncx>'''
    with open(os.path.join(work_dir, "OEBPS", "toc.ncx"), "w", encoding="utf-8") as f:
        f.write(ncx_xml)

    epub_path = os.path.join(tmp_dir, "with_frontmatter.epub")
    with zipfile.ZipFile(epub_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.write(os.path.join(work_dir, "mimetype"), "mimetype", compress_type=zipfile.ZIP_STORED)
        for root, dirs, files in os.walk(work_dir):
            for fn in files:
                if fn == "mimetype":
                    continue
                abs_path = os.path.join(root, fn)
                rel_path = os.path.relpath(abs_path, work_dir).replace('\\', '/')
                zf.write(abs_path, rel_path)

    import shutil
    shutil.rmtree(work_dir, ignore_errors=True)
    return epub_path


def test_merge_isolated_short():
    """测试 1：孤立短章节被合并到相邻章节"""
    print("=" * 60)
    print("测试 1：孤立短章节合并")
    print("=" * 60)
    tmp_dir = tempfile.mkdtemp(prefix="epub_merge_test_")
    epub_path = create_epub_with_front_matter(tmp_dir)

    from epubeditor.core import unpack_epub
    from epubeditor.operations import merge_small_chapters
    from epubeditor.packer import apply_and_pack

    ctx = unpack_epub(epub_path)
    print("章节列表：")
    for c in ctx.chapters:
        print(f"  [{c.index}] {c.title} ({c.word_count}字) id={c.id}")

    groups, results, previews = merge_small_chapters(ctx, min_word_count=50)
    print(f"\n合并组数: {len(groups)}")
    for g, pv in zip(groups, previews):
        print(f"  组合并: {g}")
        for line in pv.changes:
            print(f"    {line}")

    # 验证 ch02(index=3) 和 ch04(index=5) 这些孤立短章都被合并
    all_merged_indices = set()
    for g in groups:
        all_merged_indices.update(g)
    print(f"\n所有被合并的索引: {sorted(all_merged_indices)}")
    assert 3 in all_merged_indices, "孤立短章 ch02 应该被合并"
    assert 5 in all_merged_indices, "孤立短章 ch04 应该被合并"

    # 实际执行打包并验证
    replacements = {}
    for g, pending_list in zip(groups, results):
        first_idx = g[0]
        for idx in g:
            replacements[idx] = []
        replacements[first_idx] = pending_list

    out = os.path.join(tmp_dir, "merged_isolated.epub")
    apply_and_pack(ctx, replacements, output_path=out)
    print(f"\n输出文件: {out} ({os.path.getsize(out)} bytes)")
    assert os.path.exists(out) and os.path.getsize(out) > 0

    # 检查输出 OPF：封面/版权/附录是否还在
    with zipfile.ZipFile(out) as zf:
        opf_xml = zf.read("OEBPS/content.opf")
    root = ET.fromstring(opf_xml)
    ns = {'opf': 'http://www.idpf.org/2007/opf'}

    manifest_ids = []
    for item in root.findall('.//opf:manifest/opf:item', ns):
        manifest_ids.append(item.get('id'))
    spine_refs = [ir.get('idref') for ir in root.findall('.//opf:spine/opf:itemref', ns)]

    print(f"\nOPF manifest ids: {manifest_ids}")
    print(f"OPF spine refs:    {spine_refs}")

    # 封面、版权、附录都应该保留
    assert 'cover' in manifest_ids, "封面 id 应保留在 manifest 中"
    assert 'copyright' in manifest_ids, "版权页 id 应保留在 manifest 中"
    assert 'appendix' in manifest_ids, "附录 id 应保留在 manifest 中"
    assert 'cover' in spine_refs, "封面应在 spine 最前面"
    assert spine_refs[0] == 'cover', "spine 第一个应该是封面"
    assert spine_refs[1] == 'copyright', "spine 第二个应该是版权页"
    assert 'appendix' in spine_refs, "附录应在 spine 中"
    assert spine_refs[-1] == 'appendix', "spine 最后一个应该是附录"

    print("\n[PASS] 孤立短章节合并 + 非正文中 xhtml 保留测试通过")
    return True


def test_title_sorting():
    """测试 2：中文数字 + 序号排序"""
    print("\n" + "=" * 60)
    print("测试 2：标题排序")
    print("=" * 60)
    from epubeditor.core import ChapterInfo, EPUBContext
    from epubeditor.operations import reorder_by_title

    chapters = []
    # 故意打乱顺序 + 混合格式
    titles = [
        "第十五章 结局",
        "第三章 发展",
        "第七章 转折",
        "第1章 开端",
        "第10章 新篇",
        "第五章 冲突",
        "第十二章 揭秘",
        "第二回 短章",
        "Chapter 2 another",
        "卷三 中卷",
    ]
    for i, t in enumerate(titles):
        chapters.append(ChapterInfo(
            index=i, id=f"c{i}", file_name=f"c{i}.xhtml", title=t,
            word_count=100, spine_position=i, file_path="",
        ))

    fake_ctx = EPUBContext(
        epub_path="", work_dir="", opf_path="", ncx_path=None,
        root_dir="", chapters=chapters,
    )
    new_chapters, pv = reorder_by_title(fake_ctx, numeric=True)
    print("排序后：")
    for c in new_chapters:
        print(f"  {c.title}")

    # 提取每个标题的数字验证是否递增
    from epubeditor.operations import _extract_any_number
    nums = []
    for c in new_chapters:
        n = _extract_any_number(c.title)
        nums.append((n if n is not None else float('inf'), c.title))

    print("\n数字解析：")
    for n, t in nums:
        print(f"  {n:>5}  {t}")

    # 有数字的应递增
    numeric_only = [n for n, _ in nums if n != float('inf')]
    for i in range(len(numeric_only) - 1):
        assert numeric_only[i] <= numeric_only[i + 1], f"排序错误: {numeric_only}"

    # 验证关键位置
    first_with_num = new_chapters[0].title
    print(f"\n数字最小的章节排在前面：{first_with_num}")
    assert "第1章" in first_with_num or "1章" in first_with_num, f"第1章应排最前，实际: {first_with_num}"

    print("\n[PASS] 标题排序测试通过")
    return True


def test_opf_preserves_cover():
    """测试 3：OPF 更新不删除封面等非正文 XHTML"""
    print("\n" + "=" * 60)
    print("测试 3：OPF 更新保留非正文 XHTML")
    print("=" * 60)
    tmp_dir = tempfile.mkdtemp(prefix="epub_opf_test_")
    epub_path = create_epub_with_front_matter(tmp_dir)

    from epubeditor.core import unpack_epub, cleanup_work_dir
    from epubeditor.packer import update_opf, repack_epub

    ctx = unpack_epub(epub_path)
    print(f"原章节数（被 _load_chapters 识别）: {len(ctx.chapters)}")
    for c in ctx.chapters:
        print(f"  [{c.index}] id={c.id} file={c.file_name}")

    # 直接更新 OPF（不做任何章节变更）
    update_opf(ctx, list(ctx.chapters))

    # 解析 OPF 验证
    tree = ET.parse(ctx.opf_path)
    root = tree.getroot()
    ns = {'opf': 'http://www.idpf.org/2007/opf'}

    manifest_items = {}
    for item in root.findall('.//opf:manifest/opf:item', ns):
        manifest_items[item.get('id')] = item.get('href')
    spine_refs = [ir.get('idref') for ir in root.findall('.//opf:spine/opf:itemref', ns)]

    print(f"\nmanifest: {manifest_items}")
    print(f"spine:    {spine_refs}")

    assert 'cover' in manifest_items, "封面 id 不应被删除"
    assert 'copyright' in manifest_items, "版权页 id 不应被删除"
    assert 'appendix' in manifest_items, "附录 id 不应被删除"
    assert spine_refs[0] == 'cover', "封面应在 spine 首位"
    assert spine_refs[-1] == 'appendix', "附录应在 spine 末尾"

    # 重新打包验证文件完整性
    out = os.path.join(tmp_dir, "opf_preserved.epub")
    repack_epub(ctx, out)
    assert os.path.exists(out) and zipfile.is_zipfile(out)

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert 'OEBPS/cover.xhtml' in names, "封面文件应在 EPUB 中"
        assert 'OEBPS/copyright.xhtml' in names, "版权页文件应在 EPUB 中"
        assert 'OEBPS/appendix.xhtml' in names, "附录文件应在 EPUB 中"

    cleanup_work_dir(ctx)
    print("\n[PASS] OPF 更新保留非正文 XHTML 测试通过")
    return True


def main():
    all_pass = True
    try:
        all_pass &= test_merge_isolated_short()
    except Exception as e:
        print(f"\n[FAIL] test_merge_isolated_short: {e}")
        import traceback
        traceback.print_exc()
        all_pass = False

    try:
        all_pass &= test_title_sorting()
    except Exception as e:
        print(f"\n[FAIL] test_title_sorting: {e}")
        import traceback
        traceback.print_exc()
        all_pass = False

    try:
        all_pass &= test_opf_preserves_cover()
    except Exception as e:
        print(f"\n[FAIL] test_opf_preserves_cover: {e}")
        import traceback
        traceback.print_exc()
        all_pass = False

    print("\n" + "=" * 60)
    if all_pass:
        print("所有三个修复点测试通过！")
        return 0
    else:
        print("存在失败的测试")
        return 1


if __name__ == "__main__":
    sys.exit(main())
