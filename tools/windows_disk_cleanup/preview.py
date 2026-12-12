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


def display_installers(plan):
    from windows_disk_cleanup import nvidia

    result = plan.summary()
    print(f"\nNVIDIA 共享旧安装包    检查 {result['groups']:,} 组，"
          f"筛选到 {result['files']:,} 个，逻辑大小 {size(result['bytes'])}。")
    print("只看已配对且满 180 天的下载，至少保留最新两组。解压数据、日志全部保留。")
    for reason, count in sorted(plan.skipped.items()):
        print(f"  {nvidia.REASONS[reason]} × {count:,}")
    if plan.blocked:
        print(f"  暂停专项清理。{nvidia.BLOCKS[plan.blocked]}")


def analyze():
    from windows_disk_cleanup import usage

    def progress(label, files):
        print(f"  正在统计 {usage.LABELS[label]}…  累计 {files:,} 个文件", flush=True)

    print("\n正在只读统计 C 盘主要目录，文件较多时需要几分钟…", flush=True)
    plan = usage.collect(progress)
    report = plan.summary()
    print(f"\nC 盘  |  可用 {size(plan.free_bytes)} / {size(plan.capacity_bytes)}  |  本轮未删除任何文件")
    print("以下为已分配的磁盘空间。只统计系统、程序、共享数据和当前账户目录。")
    for key, row in sorted(plan.categories.items(), key=lambda pair: -pair[1].allocated_bytes):
        if row.files or row.skipped:
            print(f"  {size(row.allocated_bytes):>12}    {usage.LABELS[key]}    {row.files:,} 个文件")
            for reason, count in sorted(row.skipped.items()):
                print(f"      跳过  {usage.REASONS[reason]} × {count:,}")
    print(f"已统计占用 {size(report['allocated_bytes'])}，已去重 {plan.duplicates:,} 个重复条目。")
    display_installers(plan.installers)
    print("占用不代表可释放空间。安装包与目录统计有重叠，请勿相加。")
    if plan.limited:
        print(usage.PARTIAL)
    return 3 if plan.limited else 0


def main():
    if sys.argv[1:] not in ([], ["--analyze"]):
        sys.exit("只读预览仅接受可选的 --analyze。")
    try:
        if sys.argv[1:]:
            code = analyze()
        else:
            plan = scan.collect()
            display(plan)
            code = 3 if plan.limited else 0
    except OSError:
        sys.exit(scan.FAILED)
    except KeyboardInterrupt:
        sys.exit("已中止只读扫描，未删除任何文件。")
    print("如需清理，请在本机双击同目录的 cleanup.bat 并核对范围。")
    return code


if __name__ == "__main__":
    sys.exit(main())
