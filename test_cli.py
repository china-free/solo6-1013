"""CLI 集成测试 - 直接调用模块函数"""

import io
import os
import sys
import tempfile
from contextlib import redirect_stdout, redirect_stderr

import run_tests as test_helper


def run_cli_module(args_list):
    """通过 click 测试 CLI - 直接调用 main"""
    from click.testing import CliRunner
    from epubeditor.cli import main

    runner = CliRunner()
    result = runner.invoke(main, args_list)
    return result


def main():
    tmp_dir = tempfile.mkdtemp(prefix="epub_cli_test_")
    test_epub = os.path.join(tmp_dir, "book.epub")
    test_helper.create_test_epub(test_epub)
    print(f"[OK] 测试 EPUB: {test_epub}")

    passed = 0
    failed = 0

    def check(name, condition, detail=""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"[PASS] {name}")
        else:
            failed += 1
            print(f"[FAIL] {name}")
            if detail:
                print(f"       {detail}")

    def run_and_show(name, args):
        print(f"\n--- {name}: epub-edit {' '.join(args)} ---")
        r = run_cli_module(args)
        if r.output:
            out_text = r.output[:1500]
            # 在 Windows 控制台替换不可编码字符
            try:
                print(out_text)
            except UnicodeEncodeError:
                safe = out_text.encode(sys.stdout.encoding or 'utf-8', errors='replace').decode(
                    sys.stdout.encoding or 'utf-8', errors='replace'
                )
                print(safe)
        if r.exit_code != 0 and r.exception:
            import traceback
            traceback.print_exception(type(r.exception), r.exception, r.exception.__traceback__)
        return r

    # list
    r = run_and_show("list", ["list", test_epub])
    check("list 退出码", r.exit_code == 0, f"exit={r.exit_code}")
    check("list 包含章节", r.exit_code == 0 and "多标题章节" in r.output, "缺少章节标题")

    # 各命令 --help
    for cmd in ["split", "merge", "reorder", "rename"]:
        r = run_and_show(f"{cmd} --help", [cmd, "--help"])
        check(f"{cmd} --help", r.exit_code == 0)

    # split --preview --auto
    r = run_and_show("split --preview --auto", ["split", test_epub, "-l", "2", "--auto", "--preview"])
    check("split preview", r.exit_code == 0, f"exit={r.exit_code}")
    check("split preview 包含拆分", "拆分" in r.output or "SPLIT" in r.output)

    # split 实际执行 (非交互 -y)
    out_split = os.path.join(tmp_dir, "split.epub")
    r = run_and_show("split -y", ["split", test_epub, "-l", "2", "--auto", "-y", "-o", out_split])
    check("split 执行退出码", r.exit_code == 0, f"exit={r.exit_code}, stderr={r.output}")
    check("split 输出文件存在", os.path.exists(out_split))

    # merge --preview
    r = run_and_show("merge --preview", ["merge", test_epub, "-r", "1-2", "--preview"])
    check("merge preview", r.exit_code == 0)
    check("merge preview 包含合并", "合并" in r.output or "MERGE" in r.output)

    # merge 实际执行
    out_merge = os.path.join(tmp_dir, "merge.epub")
    r = run_and_show("merge -y", ["merge", test_epub, "-r", "1-2", "-y", "-o", out_merge])
    check("merge 执行退出码", r.exit_code == 0)
    check("merge 输出文件存在", os.path.exists(out_merge))

    # merge --auto --preview
    r = run_and_show("merge --auto --preview", ["merge", test_epub, "--auto", "--min-words", "100", "--preview"])
    check("merge auto preview", r.exit_code == 0)

    # reorder --by-title --preview
    r = run_and_show("reorder --by-title --preview", ["reorder", test_epub, "--by-title", "--preview"])
    check("reorder by-title preview", r.exit_code == 0)
    check("reorder 包含排序", "排序" in r.output or "REORDER" in r.output)

    # reorder 实际执行
    out_reorder = os.path.join(tmp_dir, "reorder.epub")
    r = run_and_show("reorder --reverse -y", ["reorder", test_epub, "--reverse", "-y", "-o", out_reorder])
    check("reorder 执行退出码", r.exit_code == 0)
    check("reorder 输出存在", os.path.exists(out_reorder))

    # rename --numbering --preview
    r = run_and_show("rename --numbering --preview", ["rename", test_epub, "--numbering", "第{num}回 ", "--preview"])
    check("rename numbering preview", r.exit_code == 0)
    check("rename 包含重命名", "重命名" in r.output or "RENAME" in r.output)

    # rename 实际执行
    out_rename = os.path.join(tmp_dir, "rename.epub")
    r = run_and_show(
        "rename -y",
        ["rename", test_epub, "--numbering", "第{num}章 ", "-y", "-o", out_rename]
    )
    check("rename 执行退出码", r.exit_code == 0, f"exit={r.exit_code}")
    check("rename 输出存在", os.path.exists(out_rename))

    # rename 正则替换
    r = run_and_show(
        "rename --pattern --preview",
        ["rename", test_epub, "--pattern", r"第(\d+)章", "--replace", r"Chapter \1", "--preview"]
    )
    check("rename pattern preview", r.exit_code == 0)

    # 验证输出文件可以再次被 list 解析
    r = run_and_show("list rename 输出", ["list", out_rename])
    check("list 处理后文件", r.exit_code == 0)

    print(f"\n===== 结果: {passed} 通过, {failed} 失败 =====")
    print(f"临时目录: {tmp_dir}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
