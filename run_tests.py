"""快速冒烟测试 - 创建一个测试 EPUB 并验证所有命令"""

import os
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


def create_test_epub(output_path: str, num_chapters: int = 5, multi_heading: bool = True):
    """创建一个测试用 EPUB 文件"""
    work_dir = tempfile.mkdtemp(prefix="test_epub_")

    os.makedirs(os.path.join(work_dir, "META-INF"), exist_ok=True)
    os.makedirs(os.path.join(work_dir, "OEBPS"), exist_ok=True)

    # mimetype
    with open(os.path.join(work_dir, "mimetype"), "w", encoding="utf-8") as f:
        f.write("application/epub+zip")

    # container.xml
    container_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>'''
    with open(os.path.join(work_dir, "META-INF", "container.xml"), "w", encoding="utf-8") as f:
        f.write(container_xml)

    # 生成章节 HTML
    chapter_files = []
    for i in range(1, num_chapters + 1):
        # 第一章放多个 h2 标题用于测试拆分
        if i == 1 and multi_heading:
            html = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">
<head>
  <title>多标题章节</title>
  <meta charset="utf-8"/>
</head>
<body>
<h1>多标题章节</h1>
<h2>第一节 初入江湖</h2>
<p>这是第一节的内容，主角刚刚踏入江湖，心中充满了对未知的期待。一路上山清水秀，风景如画。</p>
<p>他走过了一座又一座城镇，见识了各种各样的人。有善良的客栈老板，也有狡诈的市井小人。</p>
<h2>第二节 偶遇故知</h2>
<p>在一个风雨交加的夜晚，他遇到了多年未见的老朋友。两人把酒言欢，畅聊往事。</p>
<p>朋友告诉他江湖上最近发生的大事，以及各大门派的动向。</p>
<h2>第三节 初露锋芒</h2>
<p>在一次比武大会上，他凭借过人的武艺，一举夺魁，名声大振。</p>
<p>各大门派纷纷抛出橄榄枝，邀请他加入。</p>
</body>
</html>'''
            file_name = "chapter01.xhtml"
        elif i == 2:
            # 非常短的章节用于测试合并
            html = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">
<head>
  <title>短章A</title>
  <meta charset="utf-8"/>
</head>
<body>
<h2>短章A</h2>
<p>很短的内容。</p>
</body>
</html>'''
            file_name = "chapter02.xhtml"
        elif i == 3:
            html = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">
<head>
  <title>短章B</title>
  <meta charset="utf-8"/>
</head>
<body>
<h2>短章B</h2>
<p>这也是一段较短的章节内容，用于测试自动合并。</p>
</body>
</html>'''
            file_name = "chapter03.xhtml"
        else:
            html = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">
<head>
  <title>第{i}章 普通章节标题</title>
  <meta charset="utf-8"/>
</head>
<body>
<h2>第{i}章 普通章节标题</h2>
<p>这是第{i}章的正文内容。讲述了主角在江湖中的一系列冒险故事，情节跌宕起伏，引人入胜。</p>
<p>在一个阳光明媚的早晨，他收拾行囊，踏上了新的旅程。一路上，鸟语花香，春意盎然。</p>
<p>他遇到了一位神秘的老者，老者给了他一本武功秘籍，并嘱咐他勤加练习，不可懈怠。</p>
<p>此后的日子里，他日夜苦练，终于将秘籍中的武功练到了出神入化的境界。</p>
</body>
</html>'''
            file_name = f"chapter{i:02d}.xhtml"

        file_path = os.path.join(work_dir, "OEBPS", file_name)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(html)
        chapter_files.append((f"ch{i:02d}", file_name, f"第{i}章" if i > 1 else "多标题章节"))

    # content.opf
    opf_items = ""
    opf_itemrefs = ""
    for ch_id, ch_file, ch_title in chapter_files:
        opf_items += f'    <item id="{ch_id}" href="{ch_file}" media-type="application/xhtml+xml"/>\n'
        opf_itemrefs += f'    <itemref idref="{ch_id}"/>\n'

    opf_items += '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'

    opf_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<package version="2.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>测试电子书</dc:title>
    <dc:identifier id="BookId">test-book-001</dc:identifier>
    <dc:creator>测试作者</dc:creator>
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

    # toc.ncx
    nav_points = ""
    for idx, (ch_id, ch_file, ch_title) in enumerate(chapter_files, 1):
        nav_points += f'''    <navPoint id="navPoint-{idx}" playOrder="{idx}">
      <navLabel><text>{ch_title}</text></navLabel>
      <content src="{ch_file}"/>
    </navPoint>
'''

    ncx_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="test-book-001"/>
  </head>
  <docTitle><text>测试电子书</text></docTitle>
  <navMap>
{nav_points}
  </navMap>
</ncx>'''

    with open(os.path.join(work_dir, "OEBPS", "toc.ncx"), "w", encoding="utf-8") as f:
        f.write(ncx_xml)

    # 打包 EPUB
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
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
    return output_path


def run_tests():
    """运行冒烟测试"""
    tmp_dir = tempfile.mkdtemp(prefix="epub_test_")
    test_epub = os.path.join(tmp_dir, "test.epub")
    create_test_epub(test_epub)
    print(f"[OK] 测试 EPUB 已创建: {test_epub}")

    # 测试 import
    print("\n--- 测试导入 ---")
    try:
        from epubeditor.core import unpack_epub, cleanup_work_dir
        from epubeditor.operations import (
            split_chapter_by_heading, split_auto,
            merge_chapters, merge_small_chapters,
            reorder_chapters, reorder_by_title,
            rename_chapters,
        )
        from epubeditor.packer import apply_and_pack
        print("[OK] 所有模块导入成功")
    except Exception as e:
        print(f"[FAIL] 导入失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试 list
    print("\n--- 测试解包和列表 ---")
    try:
        ctx = unpack_epub(test_epub)
        print(f"[OK] 解包成功，章节数: {len(ctx.chapters)}")
        for c in ctx.chapters:
            print(f"  [{c.spine_position}] {c.id} | {c.title} ({c.word_count}字) -> {c.file_name}")
    except Exception as e:
        print(f"[FAIL] 解包失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试 split
    print("\n--- 测试拆分 (split index=0 by h2) ---")
    try:
        pending, pv = split_chapter_by_heading(ctx, 0, 2)
        print(f"[OK] 拆分预览: {pv.description}")
        for ch in pv.changes:
            print(f"  {ch}")
        print(f"  拆分出 {len(pending)} 个章节")
        for p in pending:
            print(f"    {p.id}: {p.title} ({p.word_count}字)")
    except Exception as e:
        print(f"[FAIL] 拆分失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试 merge
    print("\n--- 测试合并 (merge indices=1,2) ---")
    try:
        pending, pv = merge_chapters(ctx, [1, 2])
        print(f"[OK] 合并预览: {pv.description}")
        for ch in pv.changes:
            print(f"  {ch}")
    except Exception as e:
        print(f"[FAIL] 合并失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试 reorder
    print("\n--- 测试重排 (reverse) ---")
    try:
        new_order = list(reversed(range(len(ctx.chapters))))
        reordered, pv = reorder_chapters(ctx, new_order)
        print(f"[OK] 重排预览: {pv.description}")
        for c in reordered:
            print(f"  [{c.spine_position}] {c.title}")
    except Exception as e:
        print(f"[FAIL] 重排失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试 rename
    print("\n--- 测试重命名 (添加编号) ---")
    try:
        renamed, pv = rename_chapters(ctx, add_numbering="第{num}章 ", start_number=1)
        print(f"[OK] 重命名预览: {pv.description}")
        for ch in pv.changes:
            print(f"  {ch}")
    except Exception as e:
        print(f"[FAIL] 重命名失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试完整打包流程 - 拆分
    print("\n--- 测试完整流程: 拆分并打包 ---")
    try:
        from epubeditor.core import unpack_epub as unpack2
        ctx2 = unpack2(test_epub)
        pending_list, _ = split_auto(ctx2, 2, 2)
        replacements = {}
        for idx, p_list in pending_list:
            replacements[idx] = p_list
        out1 = os.path.join(tmp_dir, "test_split.epub")
        apply_and_pack(ctx2, replacements, output_path=out1)
        print(f"[OK] 拆分输出: {out1} (大小: {os.path.getsize(out1)} bytes)")
        cleanup_work_dir(ctx2)

        # 验证输出是合法 zip
        assert zipfile.is_zipfile(out1), "输出不是合法的 ZIP 文件"
        with zipfile.ZipFile(out1) as zf:
            names = zf.namelist()
            assert "mimetype" in names, "缺少 mimetype"
            assert "META-INF/container.xml" in names, "缺少 container.xml"
            xhtml_files = [n for n in names if n.endswith('.xhtml')]
            print(f"  输出包含 {len(xhtml_files)} 个 XHTML 文件:")
            for xf in xhtml_files:
                print(f"    {xf}")
    except Exception as e:
        print(f"[FAIL] 拆分打包失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试完整打包流程 - 合并
    print("\n--- 测试完整流程: 合并并打包 ---")
    try:
        from epubeditor.core import unpack_epub as unpack3
        ctx3 = unpack3(test_epub)
        pending, _ = merge_chapters(ctx3, [1, 2])
        replacements = {1: [pending], 2: []}
        out2 = os.path.join(tmp_dir, "test_merge.epub")
        apply_and_pack(ctx3, replacements, output_path=out2)
        print(f"[OK] 合并输出: {out2} (大小: {os.path.getsize(out2)} bytes)")
        cleanup_work_dir(ctx3)

        with zipfile.ZipFile(out2) as zf:
            xhtml_files = [n for n in zf.namelist() if n.endswith('.xhtml')]
            print(f"  输出包含 {len(xhtml_files)} 个 XHTML 文件")
            for xf in xhtml_files:
                print(f"    {xf}")
    except Exception as e:
        print(f"[FAIL] 合并打包失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 测试重命名打包
    print("\n--- 测试完整流程: 重命名并打包 ---")
    try:
        from epubeditor.core import unpack_epub as unpack4
        ctx4 = unpack4(test_epub)
        renamed, _ = rename_chapters(ctx4, add_numbering="第{num}回 ", start_number=1, number_width=3)
        out3 = os.path.join(tmp_dir, "test_rename.epub")
        apply_and_pack(ctx4, {}, renamed_chapters=renamed, output_path=out3)
        print(f"[OK] 重命名输出: {out3} (大小: {os.path.getsize(out3)} bytes)")
        cleanup_work_dir(ctx4)
    except Exception as e:
        print(f"[FAIL] 重命名打包失败: {e}")
        import traceback
        traceback.print_exc()
        return 1

    # 清理
    cleanup_work_dir(ctx)
    print(f"\n[PASS] 所有测试通过! 临时目录: {tmp_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(run_tests())
