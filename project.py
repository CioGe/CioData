# -*- coding: utf-8 -*-
"""
项目文件：把「我现在开着的一切」打包成一个 .cioproj，下次一键还原。

和 session.py 的分工（两者刻意不同，别合并）：
  session  只记「数据源引用 + 视图进度」，数据本身不落盘 —— 目标是不让你重新找文件；
  project  把数据本体也装进去 —— 目标是**换机器、源文件被删/改名也能开**。
所以项目文件比 session 大，但它是自包含的。

格式：一个标准 zip 包（标准库 zipfile 写，扩展名 .cioproj），内部：
  meta.json    项目信息 + 视图状态 + 列类型表（纯 JSON，可以解压出来人工看）
  layout.json  数据展示页布局（每张图 / 表 / 文字的网格位置与全部配置）
  data.csv     已加载数据的快照（UTF-8，无索引列）

为什么用 CSV 而不是 parquet / pickle：
  - 便携版运行时里没有 pyarrow，为了存一次数据去装几十 MB 依赖不值得；
  - pickle 是把别人的字节码还原成对象，等于执行别人的代码，项目文件是要来回传的；
  - CSV 用户还能双击打开瞄一眼，文件坏了能自己救。
  代价是「类型」丢失 —— meta.json 里的 columns/dtypes 就是用来把类型救回来的。

本模块只做纯逻辑（打包 / 校验 / 还原），不 import Tk，selfcheck 可以直接断言。
"""

import io
import json
import os
import zipfile
from datetime import datetime

import pandas as pd

SCHEMA_VERSION = 1
EXT = ".cioproj"
MAGIC = "ciodata-project"
# 兼容读取：将来结构升级时在这里放旧版本号
READABLE_VERSIONS = (1,)

_META = "meta.json"
_LAYOUT = "layout.json"
_DATA = "data.csv"

MAX_SQL_LEN = 20000
MAX_COLS = 500
MAX_TEXT = 20000
# 提示用：超过这个行数，保存/加载要等几秒，界面上会走后台任务
BIG_ROWS = 200000


class ProjectError(Exception):
    """项目文件不可用。code 对应 i18n 的 project.<code> 文案。"""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = str(detail)
        super().__init__(f"{code}: {self.detail}" if self.detail else code)


# ==================== 类型表 ====================
def _kind_of(series):
    """把一列压成四种可还原的类型标签。

    int 带缺失值时 pandas 自己就会把它变成 float，这里不用特殊处理；
    object 列一律按 str 存 —— 它本来就是「混着东西」，还原成字符串最不意外。
    """
    k = series.dtype.kind
    if k in "iu":
        return "int"
    if k == "f":
        return "float"
    if k == "b":
        return "bool"
    if k == "M":
        return "datetime"
    return "str"


def dtypes_of(df):
    """按列顺序返回类型标签列表（用位置对齐，避免重名列互相覆盖）。"""
    return [_kind_of(df[c]) for c in df.columns]


def _coerce(series, kind):
    """把 CSV 读回来的字符串列尽量还原成原来的类型。失败就原样留着，绝不抛。"""
    try:
        if kind == "int":
            num = pd.to_numeric(series, errors="coerce")
            # 有缺失就不回 int（pandas 存不了 int+NaN），保持 float
            return num.astype("int64") if num.notna().all() else num
        if kind == "float":
            return pd.to_numeric(series, errors="coerce")
        if kind == "bool":
            txt = series.astype(str).str.strip().str.lower()
            return txt.isin(("true", "1", "yes", "是")).astype(bool)
        if kind == "datetime":
            return pd.to_datetime(series, errors="coerce")
    except Exception:
        pass
    return series


# ==================== 保存 ====================
def _str(value, limit=500):
    if not isinstance(value, str):
        return ""
    return value[:limit]


def _int(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if low <= value <= high else default


def _snippets(slots, max_slots=50):
    """清洗 SQL 片段槽位：只留 dict，限制数量与字段长度，坏数据直接丢弃。"""
    if not isinstance(slots, list):
        return None
    out = []
    for item in slots[:max_slots]:
        if not isinstance(item, dict):
            continue
        out.append({
            "name": _str(item.get("name"), 500),
            "sql": _str(item.get("sql"), MAX_SQL_LEN),
        })
    return out


def collect(df, source=None, source_name="", sql="", result_sql="",
            visible_columns=None, page=1, page_size=None, layout=None,
            language="zh", theme="light", semantic_path="", semantic_name="",
            page_name="data", sql_snippets=None):
    """把界面上的状态收成一个 ctx（主线程做，只复制引用不复制大数据）。

    df 就是已加载的原始数据（loaded_df），不是筛选后的视图 ——
    视图能由 result_sql + visible_columns 重建，存原始数据才不会丢列。
    """
    cols = [str(c) for c in (df.columns if df is not None else [])]
    return {
        "df": df,
        "meta": {
            "magic": MAGIC,
            "v": SCHEMA_VERSION,
            "app": "",
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": source if isinstance(source, dict) else None,
            "source_name": _str(source_name, 500),
            "sql": _str(sql, MAX_SQL_LEN),
            "result_sql": _str(result_sql, MAX_SQL_LEN),
            "visible_columns": [str(c) for c in (visible_columns or [])][:MAX_COLS],
            "page": _int(page, 1, 1, 1000000),
            "page_size": None if page_size is None else _int(page_size, 100, 1, 1000000),
            "language": _str(language, 8),
            "theme": _str(theme, 8),
            "semantic_path": _str(semantic_path, 2000),
            "semantic_name": _str(semantic_name, 500),
            "page_name": page_name if page_name in ("data", "dashboard") else "data",
            # SQL 片段 DIY 存储：跟着项目走，而不是只留在本机 settings.json
            "sql_snippets": _snippets(sql_snippets),
            "rows": int(len(df)) if df is not None else 0,
            "columns": cols[:MAX_COLS],
            "dtypes": dtypes_of(df)[:MAX_COLS] if df is not None else [],
        },
        "layout": layout if isinstance(layout, dict) else {},
    }


def save(path, ctx):
    """写项目文件。先写同目录临时文件再原子替换 —— 写到一半断电不会毁掉旧项目。

    返回 True；失败抛 ProjectError / OSError，由调用方翻译成界面文案。
    """
    df = (ctx or {}).get("df")
    if df is None:
        raise ProjectError("need_data")
    meta = dict((ctx or {}).get("meta") or {})
    layout = (ctx or {}).get("layout") or {}
    meta["magic"] = MAGIC
    meta["v"] = SCHEMA_VERSION
    meta["name"] = os.path.basename(path)
    if not meta.get("app"):
        try:
            import config
            meta["app"] = str(getattr(config, "APP_VERSION", ""))
        except Exception:
            meta["app"] = ""

    path = os.path.abspath(path)
    folder = os.path.dirname(path) or "."
    if not os.path.isdir(folder):
        raise ProjectError("save_failed", folder)
    tmp = os.path.join(folder, ".~cioproj_%d.tmp" % os.getpid())
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            zf.writestr(_META, json.dumps(meta, ensure_ascii=False, indent=2))
            zf.writestr(_LAYOUT, json.dumps(layout, ensure_ascii=False, indent=2))
            # 流式写 CSV：100 万行也不吃内存
            with zf.open(_DATA, "w", force_zip64=True) as raw:
                with io.TextIOWrapper(raw, encoding="utf-8", newline="") as fh:
                    df.to_csv(fh, index=False)
        os.replace(tmp, path)
    except ProjectError:
        raise
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise ProjectError("save_failed", str(e))
    return True


# ==================== 加载 ====================
def read_meta(path):
    """只读 meta.json（不读数据），用于预览 / 校验。"""
    if not os.path.isfile(path):
        raise ProjectError("not_found", path)
    if not zipfile.is_zipfile(path):
        raise ProjectError("bad_file", path)
    try:
        with zipfile.ZipFile(path) as zf:
            raw = zf.read(_META).decode("utf-8", "replace")
    except KeyError:
        raise ProjectError("bad_file", _META)
    except Exception as e:
        raise ProjectError("bad_file", str(e))
    try:
        meta = json.loads(raw)
    except Exception as e:
        raise ProjectError("bad_file", str(e))
    if not isinstance(meta, dict) or meta.get("magic") != MAGIC:
        raise ProjectError("bad_file", "magic")
    if meta.get("v") not in READABLE_VERSIONS:
        raise ProjectError("newer", meta.get("v"))
    return meta


def load(path):
    """读项目文件，返回 {"meta": {...}, "layout": {...}, "df": DataFrame}。

    数据读坏了抛 ProjectError("bad_data")，交给界面提示；绝不返回半截数据。
    """
    meta = read_meta(path)
    try:
        with zipfile.ZipFile(path) as zf:
            with zf.open(_DATA) as raw:
                with io.TextIOWrapper(raw, encoding="utf-8", newline="") as fh:
                    df = pd.read_csv(fh, dtype=str, keep_default_na=True,
                                     low_memory=False)
            try:
                layout = json.loads(zf.read(_LAYOUT).decode("utf-8", "replace"))
            except Exception:
                layout = {}
    except KeyError as e:
        raise ProjectError("bad_data", "缺少 %s" % e)
    except ProjectError:
        raise
    except Exception as e:
        raise ProjectError("bad_data", str(e))

    if not isinstance(layout, dict):
        layout = {}
    if df is None or len(df.columns) == 0 or len(df) == 0:
        raise ProjectError("empty")

    # 列名以 meta 为准：pandas 读 CSV 会把重名列改名成 a / a.1，元数据里存着原名
    names = meta.get("columns")
    if isinstance(names, list) and len(names) == len(df.columns):
        df.columns = [str(n) for n in names]

    # 按 meta 里的类型表逐列还原（位置对齐，重名列也不会串）
    kinds = meta.get("dtypes")
    if isinstance(kinds, list) and len(kinds) == len(df.columns):
        cols = [_coerce(df.iloc[:, i], kinds[i]) for i in range(len(df.columns))]
        df = pd.concat(cols, axis=1)
        df.columns = [str(n) for n in names] if isinstance(names, list) else list(df.columns)
    else:
        # 没有类型表（手改过的文件）：整表猜一次，比全字符串好用
        try:
            df = df.infer_objects()
        except Exception:
            pass

    return {"meta": meta, "layout": layout, "df": df}


# ==================== 其它 ====================
def describe(meta):
    """一行摘要，给状态栏 / 提示用。"""
    if not isinstance(meta, dict):
        return ""
    rows = meta.get("rows") or 0
    cols = len(meta.get("columns") or [])
    return "%s · %s 行 × %s 列" % (meta.get("created") or "", rows, cols)


def suggest_name(source_name="", current_path=""):
    """保存对话框默认文件名：沿用上次项目名，否则用数据源名。"""
    base = ""
    if current_path:
        base = os.path.splitext(os.path.basename(current_path))[0]
    if not base and source_name:
        base = os.path.splitext(str(source_name).split(" / ")[0])[0]
    base = "".join(ch for ch in base if ch not in '\\/:*?"<>|').strip() or "project"
    return base + EXT
