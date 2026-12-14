"""版本安装：version JSON / client.jar / libraries / natives / assets。

文件来自 Mojang 官方地址（或 BMCLAPI 镜像，见 download.rewrite_url），
带 SHA1 校验，已存在且校验通过则跳过。v0.8 起安装走多线程下载引擎，
并提供文件补全与修复（check_version_files / repair_version，支持
dry-run 只报告不下载）。
"""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .download import (DownloadEngine, DownloadError, download_file,
                       file_ok)
from .manifest import Manifest, fetch_manifest
from .rules import current_platform, evaluate_rules

ASSETS_BASE = "https://resources.download.minecraft.net"

# progress(done_items, total_items, message)
InstallProgress = Callable[[int, int, str], None]


@dataclass
class DownloadItem:
    url: str
    dest: Path
    sha1: str | None = None
    size: int | None = None
    label: str = ""
    sha512: str | None = None
    kind: str = ""   # client/library/native/asset/asset-index/version-json


@dataclass
class InstallResult:
    version_id: str
    version_json: dict
    downloaded: int = 0
    skipped: int = 0
    natives_dir: Path | None = None


def version_dir(game_dir: Path, version_id: str) -> Path:
    return Path(game_dir) / "versions" / version_id


def client_jar_path(game_dir: Path, version_id: str) -> Path:
    return version_dir(game_dir, version_id) / f"{version_id}.jar"


def library_dest(game_dir: Path, artifact: dict) -> Path:
    return Path(game_dir) / "libraries" / artifact["path"]


def native_classifier(library: dict, os_name: str, arch: str) -> str | None:
    """libraries[].natives 映射，如 {"windows": "natives-windows-${arch}"}。"""
    natives = library.get("natives") or {}
    template = natives.get(os_name)
    if not template:
        return None
    return template.replace("${arch}", "64" if arch in ("x86_64", "arm64") else "32")


def asset_object_relpath(hash_: str) -> str:
    return f"{hash_[:2]}/{hash_}"


def asset_object_url(hash_: str) -> str:
    return f"{ASSETS_BASE}/{asset_object_relpath(hash_)}"


def collect_library_items(version_json: dict, game_dir: Path,
                          os_name: str | None = None,
                          arch: str | None = None) -> tuple[list[DownloadItem], list[DownloadItem]]:
    """返回 (普通 libraries, natives jars)。按 rules 过滤当前平台。"""
    os_name, arch = (os_name, arch) if os_name and arch else current_platform()
    libs: list[DownloadItem] = []
    natives: list[DownloadItem] = []
    for lib in version_json.get("libraries", []):
        if not evaluate_rules(lib.get("rules"), os_name, arch):
            continue
        downloads = lib.get("downloads") or {}
        artifact = downloads.get("artifact")
        if artifact and artifact.get("url"):
            libs.append(DownloadItem(
                url=artifact["url"], dest=library_dest(game_dir, artifact),
                sha1=artifact.get("sha1"), size=artifact.get("size"),
                label=lib.get("name", artifact.get("path", "")),
                kind="library"))
        classifier = native_classifier(lib, os_name, arch)
        if classifier:
            cls = (downloads.get("classifiers") or {}).get(classifier)
            if cls and cls.get("url"):
                natives.append(DownloadItem(
                    url=cls["url"], dest=library_dest(game_dir, cls),
                    sha1=cls.get("sha1"), size=cls.get("size"),
                    label=f"{lib.get('name', '')} ({classifier})",
                    kind="native"))
    return libs, natives


def extract_natives(native_jars: list[Path], natives_dir: Path,
                    exclude: list[str] | None = None) -> int:
    """把 natives jar 解压到 natives_dir（跳过 META-INF 与签名文件）。"""
    natives_dir.mkdir(parents=True, exist_ok=True)
    exclude = exclude or []
    count = 0
    for jar in native_jars:
        if not jar.is_file():
            continue
        with zipfile.ZipFile(jar) as zf:
            for name in zf.namelist():
                if name.endswith("/") or name.startswith("META-INF/"):
                    continue
                if any(name.startswith(e) for e in exclude):
                    continue
                target = natives_dir / Path(name).name
                target.write_bytes(zf.read(name))
                count += 1
    return count


def _run_items(items: list[DownloadItem], done: int, total: int,
               progress: InstallProgress | None,
               result: InstallResult,
               workers: int = 8,
               source: str | None = None,
               on_engine=None) -> int:
    """用多线程引擎下载一批文件；任一失败抛 DownloadError 汇总。"""
    if not items:
        return done
    base_done = done

    def on_progress(snapshot) -> None:
        if progress:
            progress(base_done + snapshot.done_tasks, total,
                     snapshot.describe())

    engine = DownloadEngine(workers=workers, source=source,
                            on_progress=on_progress,
                            record_label="版本文件下载")
    if on_engine:
        on_engine(engine)  # GUI 借此暂停/取消
    for item in items:
        engine.add(item.url, item.dest, sha1=item.sha1,
                   sha512=item.sha512, size=item.size,
                   label=item.label or item.dest.name)
    outcome = engine.run()
    result.downloaded += outcome.downloaded
    result.skipped += outcome.skipped
    if outcome.failed or outcome.cancelled:
        bad = outcome.failed + outcome.cancelled
        detail = "；".join(f"{t.label}：{t.error or t.status}"
                            for t in bad[:5])
        raise DownloadError(
            f"{len(bad)} 个文件下载失败（其余已完成，可重试续传）：{detail}")
    return base_done + len(items)


def collect_asset_items(version_json: dict, game_dir: Path,
                        index_data: dict | None = None,
                        source: str | None = None,
                        download_index: bool = True
                        ) -> tuple[list[DownloadItem], DownloadItem | None]:
    """收集 assets objects 下载项；index_data 未给时按需下载 asset index。

    返回 (asset_items, index_item)。index_item 是 asset index 本身的
    下载项（供修复检查）；download_index=False 且本地无 index 时
    asset_items 为空（dry-run 无法枚举 objects，调用方需说明）。
    """
    game_dir = Path(game_dir)
    asset_index = version_json.get("assetIndex") or {}
    if not asset_index.get("url") or not asset_index.get("id"):
        return [], None
    index_path = (game_dir / "assets" / "indexes"
                  / f"{asset_index['id']}.json")
    index_item = DownloadItem(
        url=asset_index["url"], dest=index_path,
        sha1=asset_index.get("sha1"), size=asset_index.get("size"),
        label=f"assets index {asset_index['id']}", kind="asset-index")
    if index_data is None:
        if file_ok(index_path, index_item.sha1, index_item.size):
            try:
                index_data = json.loads(
                    index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                index_data = None
        if index_data is None and download_index:
            download_file(index_item.url, index_path,
                          sha1=index_item.sha1, size=index_item.size,
                          source=source)
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
    items: list[DownloadItem] = []
    seen_hashes: set[str] = set()
    for obj in ((index_data or {}).get("objects") or {}).values():
        h = obj.get("hash") or ""
        if not h or h in seen_hashes:
            continue
        seen_hashes.add(h)
        items.append(DownloadItem(
            url=asset_object_url(h),
            dest=game_dir / "assets" / "objects" / asset_object_relpath(h),
            sha1=h, size=obj.get("size"), label=f"assets {h[:8]}",
            kind="asset"))
    return items, index_item


def collect_version_items(version_id: str, version_json: dict,
                          game_dir: Path, include_assets: bool = True,
                          index_data: dict | None = None,
                          source: str | None = None,
                          download_index: bool = True
                          ) -> tuple[list[DownloadItem], list[DownloadItem]]:
    """汇总一个版本全部文件：返回 (全部下载项, natives 项)。

    含 client.jar、libraries、natives jars、asset index 与 assets
    objects（include_assets 时）。不含 version JSON 本身。
    """
    game_dir = Path(game_dir)
    libs, native_items = collect_library_items(version_json, game_dir)
    items: list[DownloadItem] = []
    client = (version_json.get("downloads") or {}).get("client") or {}
    if client.get("url"):
        items.append(DownloadItem(
            url=client["url"], dest=client_jar_path(game_dir, version_id),
            sha1=client.get("sha1"), size=client.get("size"),
            label=f"{version_id}.jar", kind="client"))
    items += libs + native_items
    if include_assets:
        asset_items, index_item = collect_asset_items(
            version_json, game_dir, index_data=index_data, source=source,
            download_index=download_index)
        if index_item is not None:
            items.append(index_item)
        items += asset_items
    return items, native_items


@dataclass
class RepairEntry:
    item: DownloadItem
    status: str   # ok / missing / corrupt（存在但大小或哈希不符）

    def to_dict(self) -> dict:
        return {"label": self.item.label or self.item.dest.name,
                "path": str(self.item.dest), "kind": self.item.kind,
                "status": self.status, "size": self.item.size,
                "url": self.item.url}


@dataclass
class RepairReport:
    version_id: str
    entries: list[RepairEntry] = field(default_factory=list)
    assets_unchecked: bool = False  # asset index 缺失导致 objects 未枚举
    repaired: int = 0               # 本次实际重下的文件数（dry-run 为 0）

    @property
    def ok(self) -> list[RepairEntry]:
        return [e for e in self.entries if e.status == "ok"]

    @property
    def missing(self) -> list[RepairEntry]:
        return [e for e in self.entries if e.status == "missing"]

    @property
    def corrupt(self) -> list[RepairEntry]:
        return [e for e in self.entries if e.status == "corrupt"]

    @property
    def needs_repair(self) -> list[RepairEntry]:
        return [e for e in self.entries if e.status != "ok"]

    @property
    def healthy(self) -> bool:
        return not self.needs_repair and not self.assets_unchecked

    def summary(self) -> str:
        text = (f"版本 {self.version_id}：共 {len(self.entries)} 个文件，"
                f"正常 {len(self.ok)}，缺失 {len(self.missing)}，"
                f"损坏/不符 {len(self.corrupt)}")
        if self.assets_unchecked:
            text += "（asset index 缺失，assets objects 未能枚举检查）"
        if self.repaired:
            text += f"，已修复 {self.repaired} 个"
        return text

    def to_dict(self) -> dict:
        return {"version_id": self.version_id, "healthy": self.healthy,
                "total": len(self.entries), "ok": len(self.ok),
                "missing": len(self.missing),
                "corrupt": len(self.corrupt),
                "assets_unchecked": self.assets_unchecked,
                "repaired": self.repaired,
                "problems": [e.to_dict() for e in self.needs_repair]}


def check_version_files(version_id: str, version_json: dict,
                        game_dir: Path, include_assets: bool = True
                        ) -> RepairReport:
    """按 version JSON 校验 client/libraries/natives/assets（不下载）。

    asset index 本地缺失/损坏时只报告 index 本身缺失并置
    assets_unchecked（objects 无从枚举）；修复时下完 index 需再查一轮。
    """
    game_dir = Path(game_dir)
    items, _natives = collect_version_items(
        version_id, version_json, game_dir, include_assets=include_assets,
        download_index=False)
    report = RepairReport(version_id=version_id)
    for item in items:
        if not item.dest.is_file():
            status = "missing"
        elif file_ok(item.dest, item.sha1, item.size, sha512=item.sha512):
            status = "ok"
        else:
            status = "corrupt"
        report.entries.append(RepairEntry(item=item, status=status))
    if include_assets:
        asset_index = version_json.get("assetIndex") or {}
        index_entries = [e for e in report.entries
                         if e.item.kind == "asset-index"]
        if asset_index.get("url") and index_entries \
                and index_entries[0].status != "ok":
            report.assets_unchecked = True
    return report


def repair_version(version_id: str, game_dir: Path,
                   progress: InstallProgress | None = None,
                   manifest: Manifest | None = None,
                   include_assets: bool = True,
                   dry_run: bool = False,
                   workers: int = 8,
                   source: str | None = None,
                   on_engine=None) -> RepairReport:
    """文件补全与修复：校验后重下缺失/损坏文件（dry_run 只报告）。

    version JSON 本地缺失时先按官方清单下载（dry_run 时不下载，
    直接报错提示先安装）。asset index 修复后会再枚举一轮 assets。
    """
    game_dir = Path(game_dir)
    version_json = load_installed_version_json(game_dir, version_id)
    if version_json is None:
        if dry_run:
            raise ValueError(
                f"本地没有版本 {version_id} 的 version JSON，"
                "dry-run 无法检查，请先安装该版本")
        manifest = manifest or fetch_manifest(game_dir, source=source)
        entry = manifest.get(version_id)
        if entry is None:
            raise ValueError(f"官方版本清单中没有版本：{version_id}")
        vdir = version_dir(game_dir, version_id)
        vdir.mkdir(parents=True, exist_ok=True)
        json_path = vdir / f"{version_id}.json"
        download_file(entry.url, json_path, sha1=entry.sha1 or None,
                      source=source)
        version_json = json.loads(json_path.read_text(encoding="utf-8"))

    report = check_version_files(version_id, version_json, game_dir,
                                 include_assets=include_assets)
    if dry_run:
        return report

    result = InstallResult(version_id=version_id, version_json=version_json)
    # asset index 缺失时先单独修它，再重新枚举 assets objects
    if report.assets_unchecked:
        index_items = [e.item for e in report.needs_repair
                       if e.item.kind == "asset-index"]
        if index_items:
            _run_items(index_items, 0, len(index_items), progress, result,
                       workers=workers, source=source, on_engine=on_engine)
            report = check_version_files(version_id, version_json, game_dir,
                                         include_assets=include_assets)
    todo = [e.item for e in report.needs_repair]
    if todo:
        _run_items(todo, 0, len(todo), progress, result,
                   workers=workers, source=source, on_engine=on_engine)
        report.repaired = len(todo)
    # natives 重新解压（修复后保证与 jars 一致）
    _items, native_items = collect_version_items(
        version_id, version_json, game_dir, include_assets=False)
    natives_dir = version_dir(game_dir, version_id) / "natives"
    excludes: list[str] = []
    for lib in version_json.get("libraries", []):
        excludes += ((lib.get("extract") or {}).get("exclude") or [])
    extract_natives([i.dest for i in native_items], natives_dir, excludes)
    if progress:
        progress(len(todo), len(todo), "修复完成")
    return report


def install_version(version_id: str, game_dir: Path,
                    progress: InstallProgress | None = None,
                    manifest: Manifest | None = None,
                    include_assets: bool = True,
                    workers: int = 8,
                    source: str | None = None,
                    on_engine=None) -> InstallResult:
    """完整安装一个版本（已下载文件会跳过，可重复执行做修复）。

    workers 为并发下载线程数，source 为下载源（official/bmclapi，
    None 用全局默认源）。
    """
    game_dir = Path(game_dir)
    manifest = manifest or fetch_manifest(game_dir, source=source)
    entry = manifest.get(version_id)
    if entry is None:
        raise ValueError(f"官方版本清单中没有版本：{version_id}")

    vdir = version_dir(game_dir, version_id)
    vdir.mkdir(parents=True, exist_ok=True)
    json_path = vdir / f"{version_id}.json"
    download_file(entry.url, json_path, sha1=entry.sha1 or None,
                  source=source)
    version_json = json.loads(json_path.read_text(encoding="utf-8"))
    result = InstallResult(version_id=version_id, version_json=version_json)

    items, native_items = collect_version_items(
        version_id, version_json, game_dir, include_assets=include_assets,
        source=source)
    total = len(items) + 1
    _run_items(items, 0, total, progress, result,
               workers=workers, source=source, on_engine=on_engine)

    natives_dir = vdir / "natives"
    excludes: list[str] = []
    for lib in version_json.get("libraries", []):
        excludes += ((lib.get("extract") or {}).get("exclude") or [])
    extract_natives([i.dest for i in native_items], natives_dir, excludes)
    result.natives_dir = natives_dir
    if progress:
        progress(total, total, "安装完成")
    return result


def load_installed_version_json(game_dir: Path, version_id: str) -> dict | None:
    path = version_dir(game_dir, version_id) / f"{version_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def is_installed(game_dir: Path, version_id: str) -> bool:
    return (client_jar_path(game_dir, version_id).is_file()
            and load_installed_version_json(game_dir, version_id) is not None)
