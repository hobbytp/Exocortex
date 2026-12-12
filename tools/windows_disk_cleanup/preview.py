"""Text-only preview. This entry point has no execution mode."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_disk_cleanup import scan


def size(n):
    value = abs(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            number = f"{value}" if unit == "B" else f"{value:.2f}"
            return ("-" if n < 0 else "") + f"{number} {unit}"
        value /= 1024


def display(plan):
    report = plan.summary()
    print("\nC 盘  |  只读预览  |  本轮未删除任何文件")
    print("临时文件须创建、修改均满 7 天。浏览器仅统计已退出的配置缓存。\n")
    for key, row in report["categories"].items():
        print(f"  {scan.LABELS[key]}    {row['files']:,} 个    {size(row['bytes'])}")
        for reason, count in sorted(row["skipped"].items()):
            suffix = "" if reason in {"running", "process_unknown"} else f" × {count:,}"
            print(f"      跳过  {scan.REASONS[reason]}{suffix}")
    print(f"\n共 {report['files']:,} 个候选文件，估算 {size(report['bytes'])}。")
    print("按文件逻辑大小估算，不含回收站和系统维护，实际可用空间变化可能不同。")
    if plan.limited:
        print(scan.PARTIAL)


def main():
    if len(sys.argv) != 1:
        sys.exit("只读预览不接受额外参数。")
    try:
        plan = scan.collect()
    except OSError:
        sys.exit(scan.FAILED)
    display(plan)
    print("如需清理，请在本机双击同目录的 cleanup.bat 并核对范围。")
    return 3 if plan.limited else 0


if __name__ == "__main__":
    sys.exit(main())
