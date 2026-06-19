"""EPUB 章节编辑工具 - 命令行入口"""

import os
import sys
from typing import List, Dict, Optional, Tuple

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from .core import EPUBContext, ChapterInfo, PendingChapter, unpack_epub, cleanup_work_dir
from .operations import (
    OperationPreview,
    split_chapter_by_heading,
    split_auto,
    merge_chapters,
    merge_small_chapters,
    reorder_chapters,
    reorder_by_title,
    rename_chapters,
)
from .packer import apply_and_pack

console = Console()


def _print_chapters_table(chapters: List[ChapterInfo], title: str = "章节列表"):
    """以表格形式打印章节信息"""
    table = Table(title=title, show_lines=False, header_style="bold cyan")
    table.add_column("#", justify="right", style="dim", width=5)
    table.add_column("Spine", justify="right", width=6)
    table.add_column("ID", width=18)
    table.add_column("标题", overflow="fold")
    table.add_column("字数", justify="right", width=8)
    table.add_column("层级", justify="center", width=6)
    table.add_column("文件名", overflow="fold", style="dim")

    for chap in chapters:
        level_markers = "  " * (chap.toc_level - 1)
        table.add_row(
            str(chap.index),
            str(chap.spine_position),
            chap.id,
            f"{level_markers}{chap.title}",
            f"{chap.word_count:,}",
            str(chap.toc_level),
            chap.file_name,
        )

    console.print(table)
    total_words = sum(c.word_count for c in chapters)
    console.print(f"[dim]共 {len(chapters)} 章，总计 {total_words:,} 字[/dim]")


def _print_previews(previews: List[OperationPreview]):
    """打印操作预览"""
    if not previews:
        console.print("[yellow]⚠ 没有可执行的变更[/yellow]")
        return

    for i, pv in enumerate(previews):
        color = "cyan"
        if pv.operation == "split":
            color = "green"
        elif pv.operation == "merge":
            color = "blue"
        elif pv.operation == "reorder":
            color = "magenta"
        elif pv.operation == "rename":
            color = "yellow"

        title = f"[{color}]{pv.operation.upper()}[/{color}] {pv.description}"
        content = "\n".join(pv.changes) if pv.changes else "  (无具体变更)"
        console.print(Panel(content, title=title, border_style=color, expand=False))


def _confirm(prompt: str = "确认执行以上变更?", default: bool = False) -> bool:
    """交互式确认"""
    suffix = " [Y/n] " if default else " [y/N] "
    try:
        ans = input(prompt + suffix).strip().lower()
    except (EOFError, KeyboardInterrupt):
        console.print()
        return False
    if not ans:
        return default
    return ans in ('y', 'yes', '是', '对')


def _parse_range(spec: str, max_idx: int) -> List[int]:
    """解析范围字符串，如 '1-3,5,7-9'"""
    indices = set()
    for part in spec.split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = part.split('-', 1)
            try:
                a_i = int(a.strip())
                b_i = int(b.strip())
                for i in range(min(a_i, b_i), max(a_i, b_i) + 1):
                    if 0 <= i < max_idx:
                        indices.add(i)
            except ValueError:
                raise click.BadParameter(f"无效的范围: {part}")
        else:
            try:
                i = int(part)
                if 0 <= i < max_idx:
                    indices.add(i)
            except ValueError:
                raise click.BadParameter(f"无效的索引: {part}")
    return sorted(indices)


@click.group(invoke_without_command=True)
@click.version_option(version="0.1.0", prog_name="epub-edit")
@click.pass_context
def main(ctx):
    """EPUB 电子书章节编辑工具 - 拆分、合并、重排和重命名 EPUB 章节。

    \b
    示例:
      epub-edit list book.epub
      epub-edit split book.epub -l 2 --auto -o out.epub
      epub-edit merge book.epub -r 1-3 -o out.epub
      epub-edit rename book.epub --numbering "第{num}章 " -o out.epub
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@main.command("list")
@click.argument("epub_path", type=click.Path(exists=True, dir_okay=False))
def cmd_list(epub_path):
    """列出 EPUB 所有章节及其信息。"""
    ctx = unpack_epub(epub_path)
    try:
        _print_chapters_table(ctx.chapters, f"章节列表 - {os.path.basename(epub_path)}")
    finally:
        cleanup_work_dir(ctx)


@main.command("split")
@click.argument("epub_path", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", "output_path", type=click.Path(dir_okay=False), help="输出 EPUB 路径")
@click.option("-l", "--level", "heading_level", type=click.IntRange(1, 6), default=2, show_default=True, help="按哪个标题层级拆分 (h1-h6)")
@click.option("-i", "--index", "chapter_idx", type=int, default=None, help="指定要拆分的单个章节索引")
@click.option("--auto", "auto_split", is_flag=True, help="自动拆分所有包含多个指定标题的章节")
@click.option("--min-parts", type=int, default=2, show_default=True, help="自动拆分时最小标题数")
@click.option("--preview", is_flag=True, help="仅预览不执行")
@click.option("-y", "--yes", "assume_yes", is_flag=True, help="不提示确认直接执行")
def cmd_split(epub_path, output_path, heading_level, chapter_idx, auto_split, min_parts, preview, assume_yes):
    """按标题层级拆分章节。"""
    if chapter_idx is None and not auto_split:
        raise click.UsageError("必须指定 --index <章节索引> 或 --auto")

    ctx = unpack_epub(epub_path)
    try:
        pending_replacements: Dict[int, List[PendingChapter]] = {}
        all_previews: List[OperationPreview] = []

        if chapter_idx is not None:
            if chapter_idx < 0 or chapter_idx >= len(ctx.chapters):
                raise click.BadParameter(f"章节索引 {chapter_idx} 超出范围 (0-{len(ctx.chapters) - 1})")
            pending, pv = split_chapter_by_heading(ctx, chapter_idx, heading_level)
            if pending:
                pending_replacements[chapter_idx] = pending
                all_previews.append(pv)
            else:
                all_previews.append(pv)
        elif auto_split:
            results, previews = split_auto(ctx, heading_level, min_parts)
            for idx, pending in results:
                pending_replacements[idx] = pending
            all_previews.extend(previews)

        _print_previews(all_previews)

        if preview:
            return

        if not pending_replacements:
            console.print("[yellow]没有需要执行的拆分操作[/yellow]")
            return

        if not assume_yes and not _confirm("确认执行以上拆分操作?"):
            console.print("[yellow]操作已取消[/yellow]")
            return

        out = apply_and_pack(ctx, pending_replacements, output_path=output_path)
        console.print(f"[green]✓ 处理完成，输出文件: {out}[/green]")

    finally:
        cleanup_work_dir(ctx)


@main.command("merge")
@click.argument("epub_path", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", "output_path", type=click.Path(dir_okay=False), help="输出 EPUB 路径")
@click.option("-r", "--range", "range_spec", type=str, default=None, help="要合并的章节索引范围，如 '1-3' (必须连续)")
@click.option("-t", "--title", "merged_title", type=str, default=None, help="合并后的章节标题")
@click.option("--auto", "auto_merge", is_flag=True, help="自动合并字数过少的相邻章节")
@click.option("--min-words", type=int, default=1000, show_default=True, help="自动合并时最小字数阈值")
@click.option("--no-separator", is_flag=True, help="不插入章节分隔线")
@click.option("--preview", is_flag=True, help="仅预览不执行")
@click.option("-y", "--yes", "assume_yes", is_flag=True, help="不提示确认直接执行")
def cmd_merge(epub_path, output_path, range_spec, merged_title, auto_merge, min_words, no_separator, preview, assume_yes):
    """合并相邻章节。"""
    if range_spec is None and not auto_merge:
        raise click.UsageError("必须指定 --range <范围> 或 --auto")

    ctx = unpack_epub(epub_path)
    try:
        pending_replacements: Dict[int, List[PendingChapter]] = {}
        all_previews: List[OperationPreview] = []

        if range_spec is not None:
            indices = _parse_range(range_spec, len(ctx.chapters))
            if len(indices) < 2:
                raise click.BadParameter("至少需要 2 个章节才能合并")
            for i in range(len(indices) - 1):
                if indices[i + 1] - indices[i] != 1:
                    raise click.BadParameter("合并的章节必须连续，例如 1-3")

            pending, pv = merge_chapters(
                ctx, indices, merged_title, insert_separator=not no_separator
            )
            first_idx = indices[0]
            for idx in indices:
                pending_replacements[idx] = []
            pending_replacements[first_idx] = [pending]
            all_previews.append(pv)

        elif auto_merge:
            results, previews = merge_small_chapters(ctx, min_words)
            # 需要构建 pending_replacements
            processed_groups: List[List[int]] = []
            # 重新解析得到 groups
            if len(ctx.chapters) >= 2:
                group = []
                for idx, chapter in enumerate(ctx.chapters):
                    if chapter.word_count < min_words:
                        group.append(idx)
                    else:
                        if len(group) >= 2:
                            processed_groups.append(group)
                        group = []
                if len(group) >= 2:
                    processed_groups.append(group)

            for group, pending_list in zip(processed_groups, results):
                first_idx = group[0]
                for idx in group:
                    pending_replacements[idx] = []
                pending_replacements[first_idx] = pending_list

            all_previews.extend(previews)

        _print_previews(all_previews)

        if preview:
            return

        if not pending_replacements:
            console.print("[yellow]没有需要执行的合并操作[/yellow]")
            return

        if not assume_yes and not _confirm("确认执行以上合并操作?"):
            console.print("[yellow]操作已取消[/yellow]")
            return

        out = apply_and_pack(ctx, pending_replacements, output_path=output_path)
        console.print(f"[green]✓ 处理完成，输出文件: {out}[/green]")

    finally:
        cleanup_work_dir(ctx)


@main.command("reorder")
@click.argument("epub_path", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", "output_path", type=click.Path(dir_okay=False), help="输出 EPUB 路径")
@click.option("-n", "--new-order", "order_spec", type=str, default=None, help="新顺序，索引从0开始，如 '2,0,1,3'")
@click.option("--by-title", "sort_by_title", is_flag=True, help="按标题自动排序")
@click.option("--no-numeric", is_flag=True, help="按标题排序时不提取数字")
@click.option("--reverse", is_flag=True, help="完全反转当前顺序")
@click.option("--preview", is_flag=True, help="仅预览不执行")
@click.option("-y", "--yes", "assume_yes", is_flag=True, help="不提示确认直接执行")
def cmd_reorder(epub_path, output_path, order_spec, sort_by_title, no_numeric, reverse, preview, assume_yes):
    """重新排列章节顺序。"""
    methods = [order_spec, sort_by_title, reverse]
    if sum(1 for m in methods if m) != 1:
        raise click.UsageError("必须且只能指定一种排序方式: --new-order / --by-title / --reverse")

    ctx = unpack_epub(epub_path)
    try:
        n = len(ctx.chapters)
        new_order: Optional[List[int]] = None

        if order_spec:
            try:
                new_order = [int(x.strip()) for x in order_spec.split(',') if x.strip()]
            except ValueError:
                raise click.BadParameter(f"无效的顺序格式: {order_spec}")
            reordered_chapters, pv = reorder_chapters(ctx, new_order)
        elif sort_by_title:
            reordered_chapters, pv = reorder_by_title(ctx, numeric=not no_numeric)
        elif reverse:
            new_order = list(reversed(range(n)))
            reordered_chapters, pv = reorder_chapters(ctx, new_order)

        _print_previews([pv])

        if preview:
            console.print("\n[cyan]--- 排序后章节顺序 ---[/cyan]")
            _print_chapters_table(reordered_chapters, "排序后")
            return

        if not assume_yes and not _confirm("确认执行以上排序操作?"):
            console.print("[yellow]操作已取消[/yellow]")
            return

        out = apply_and_pack(ctx, {}, new_chapter_order=reordered_chapters, output_path=output_path)
        console.print(f"[green]✓ 处理完成，输出文件: {out}[/green]")

    finally:
        cleanup_work_dir(ctx)


@main.command("rename")
@click.argument("epub_path", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", "output_path", type=click.Path(dir_okay=False), help="输出 EPUB 路径")
@click.option("-r", "--range", "range_spec", type=str, default=None, help="指定作用范围，如 '1-5,8'")
@click.option("-p", "--pattern", type=str, default=None, help="正则匹配模式")
@click.option("--replace", "replacement", type=str, default="", show_default=True, help="替换内容")
@click.option("--prefix", type=str, default=None, help="为标题添加前缀")
@click.option("--suffix", type=str, default=None, help="为标题添加后缀")
@click.option("-n", "--numbering", type=str, default=None, help='编号前缀模板，如 "第{num}章 "，支持 {num} 占位符')
@click.option("--start", type=int, default=1, show_default=True, help="编号起始值")
@click.option("--width", type=int, default=2, show_default=True, help="编号补零宽度")
@click.option("--preview", is_flag=True, help="仅预览不执行")
@click.option("-y", "--yes", "assume_yes", is_flag=True, help="不提示确认直接执行")
def cmd_rename(epub_path, output_path, range_spec, pattern, replacement, prefix, suffix, numbering, start, width, preview, assume_yes):
    """批量修改章节标题格式。"""
    if not any([pattern, prefix, suffix, numbering]):
        raise click.UsageError("至少指定一种修改方式: --pattern / --prefix / --suffix / --numbering")

    ctx = unpack_epub(epub_path)
    try:
        indices = None
        if range_spec:
            indices = _parse_range(range_spec, len(ctx.chapters))

        renamed_chapters, pv = rename_chapters(
            ctx,
            indices=indices,
            pattern=pattern,
            replacement=replacement,
            add_prefix=prefix,
            add_suffix=suffix,
            add_numbering=numbering,
            start_number=start,
            number_width=width,
        )

        _print_previews([pv])

        if preview:
            return

        if not pv.changes or pv.changes == ["  (无变化)"]:
            console.print("[yellow]没有需要执行的重命名操作[/yellow]")
            return

        if not assume_yes and not _confirm("确认执行以上重命名操作?"):
            console.print("[yellow]操作已取消[/yellow]")
            return

        out = apply_and_pack(ctx, {}, renamed_chapters=renamed_chapters, output_path=output_path)
        console.print(f"[green]✓ 处理完成，输出文件: {out}[/green]")

    finally:
        cleanup_work_dir(ctx)


if __name__ == "__main__":
    main()
