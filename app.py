"""
运营决策大脑（ODB）- 主应用入口
多页面导航架构：账号管理 / 任务规划 / 运营诊断 / 知识库 / 总配置
"""

import streamlit as st
import pandas as pd
import json
import re
import logging
import os
import html as html_mod
import sys
import importlib
import shutil
import time
from datetime import datetime, timedelta, date


def _split_tags(s):
    """统一按英文逗号 ',' 或中文逗号 '，' 分割标签，返回去重去空列表"""
    if not s:
        return []
    parts = re.split(r'[,，]', s)
    return list({p.strip() for p in parts if p.strip()})


def _render_tag_checkbox_grid(pool: list, key_prefix: str, default_selected: list = None,
                              cols_per_row: int = 4) -> list:
    """用 st.checkbox 网格渲染预设标签选择，返回选中的标签名列表。

    用 checkbox 而非 multiselect 是为了绕开 Streamlit 弹窗内 Multiselect chunk
    动态加载时出现的 TypeError（hash 漂移导致旧 chunk 404）。
    标签按 usage_count 降序排列（常用优先），并显示使用次数。
    """
    if not pool:
        return []
    default_set = set(default_selected or [])
    # 常用优先：usage_count 降序，次数相同按名称
    pool_sorted = sorted(pool, key=lambda t: (-t.get('usage_count', 0), t['tag_name']))
    names = [t['tag_name'] for t in pool_sorted]
    usage_map = {t['tag_name']: t.get('usage_count', 0) for t in pool_sorted}

    # 标签太多时做一个快速过滤
    if len(names) > 15:
        keyword = st.text_input("🔎 过滤标签（输入关键字缩小范围）",
                                key=f"{key_prefix}_filter", placeholder="如：爆")
        if keyword:
            names = [n for n in names if keyword.lower() in n.lower()]

    rows = [names[i:i + cols_per_row] for i in range(0, len(names), cols_per_row)]
    for row in rows:
        cols = st.columns(cols_per_row)
        for col, name in zip(cols, row):
            with col:
                default_checked = name in default_set
                cb_key = f"{key_prefix}_{name}"
                usage = usage_map.get(name, 0)
                usage_disp = f" ×{usage}" if usage > 0 else ""
                st.checkbox(f"🏷️ {name}{usage_disp}", value=default_checked, key=cb_key)
    # 收集选中值
    return [n for n in names if st.session_state.get(f"{key_prefix}_{n}", False)]


def _render_quick_tag_input(prefix: str, candidate_names: list,
                            default_added: list = None) -> list:
    """快捷标签输入组件（自动补全 + 回车快捷添加 + chip 删除）。

    交互规则：
    - 输入完整标签后按回车：自动添加并清空输入框（快捷键操作）
    - 输入部分关键字：下方实时显示匹配的候选标签按钮，点击即添加（自动补全）
    - ➕ 添加按钮：兼容旧习惯，支持「新手,引流」逗号分隔批量添加
    - 已添加标签以 chip 按钮展示，点击 ✕ 移除

    :param prefix: 控件 key 前缀（不同弹窗不冲突）
    :param candidate_names: 候选标签（用于精确匹配回车与自动补全）
    :param default_added: 首次渲染时的初始已添加标签
    :return: 当前手动添加的标签列表
    """
    added_key = f"{prefix}_added_tags"
    input_key = f"{prefix}_tag_input"
    if added_key not in st.session_state:
        st.session_state[added_key] = list(dict.fromkeys(default_added or []))

    candidates_lower = {c.lower(): c for c in candidate_names}

    def _add_tags(new_tags):
        cur = st.session_state.get(added_key, [])
        merged = list(cur) + [t for t in new_tags if t not in cur]
        st.session_state[added_key] = merged

    def _on_enter():
        """回车提交：仅当输入与候选标签精确匹配时才快捷添加（避免误添半截关键字）"""
        val = st.session_state.get(input_key, '').strip()
        if not val:
            return
        matched = candidates_lower.get(val.lower())
        if matched:
            _add_tags([matched])
            st.session_state[input_key] = ''

    def _on_add_btn():
        """➕ 添加按钮：批量解析（兼容逗号分隔），无条数限制"""
        val = st.session_state.get(input_key, '')
        new_tags = _split_tags(val)
        if new_tags:
            _add_tags(new_tags)
            st.session_state[input_key] = ''

    ci, cb = st.columns([5, 1])
    with ci:
        st.text_input("✍️ 手动输入新标签（输入完整标签后按 Enter 快捷添加）",
                      key=input_key,
                      placeholder="如：引流 后按回车；或输关键字点下方候选",
                      on_change=_on_enter)
    with cb:
        st.button("➕ 添加", key=f"{prefix}_tag_add_btn", on_click=_on_add_btn,
                  use_container_width=True)

    # 自动补全候选（基于当前输入实时匹配）
    inp_val = st.session_state.get(input_key, '').strip()
    added_now = st.session_state.get(added_key, [])
    if inp_val:
        kw = inp_val.lower()
        suggestions = [n for n in candidate_names
                       if kw in n.lower() and n not in added_now][:6]
        if suggestions:
            st.caption("💡 候选标签（点击即添加）：")
            scols = st.columns(len(suggestions))
            for col, s in zip(scols, suggestions):
                with col:
                    def _add_sugg(name=s):
                        _add_tags([name])
                        st.session_state[input_key] = ''
                    st.button(f"＋ {s}", key=f"{prefix}_sugg_{s}",
                              on_click=_add_sugg, use_container_width=True)

    # 已添加标签 chips（点击 ✕ 移除）
    added_now = st.session_state.get(added_key, [])
    if added_now:
        chip_cols = st.columns(min(len(added_now), 6))
        for i, tg in enumerate(added_now):
            with chip_cols[i % len(chip_cols)]:
                def _del_chip(name=tg):
                    st.session_state[added_key] = [
                        x for x in st.session_state.get(added_key, []) if x != name
                    ]
                st.button(f"✕ {tg}", key=f"{prefix}_chip_{tg}",
                          on_click=_del_chip, use_container_width=True)

    return st.session_state.get(added_key, [])


def _color_picker_block(default_color: str, widget_key_prefix: str,
                        preset_colors: list = None) -> str:
    """统一的颜色选择控件：预设色块按钮 + st.color_picker（自带 HSL 轮盘 + HEX 输入）。

    单一真值源：st.color_picker 的值（key=f'{prefix}_cp'）。
    预设色块按钮直接写 color_picker 的 session_state key（在控件渲染前），
    不触发 st.rerun，dialog 不会关闭。
    """
    if preset_colors is None:
        preset_colors = [
            '#1565c0', '#2e7d32', '#c62828', '#6a1b9a',
            '#00838f', '#ef6c00', '#546e7a', '#d81b60'
        ]

    cp_key = f"{widget_key_prefix}_cp"

    # 预设色块按钮（在 color_picker 之前处理，写同一个 session_state key）
    st.markdown("##### 🎨 快速选色")
    pc_cols = st.columns(len(preset_colors))
    for i, pc in enumerate(preset_colors):
        with pc_cols[i]:
            if st.button(f"■", key=f"{widget_key_prefix}_preset_{i}",
                         help=f"选择 {pc}", use_container_width=True):
                st.session_state[cp_key] = pc
                # 这次 rerun 后 color_picker 会拿到新值

    # st.color_picker：唯一真值源，自带 HSL 轮盘 + HEX 输入框
    # 不设置 label_visibility="collapsed"——用户看得到 HEX 输入框
    picked = st.color_picker(
        "轮盘取色 / 手动输入 HEX 色值（如 #ff6600）",
        value=st.session_state.get(cp_key, default_color),
        key=cp_key,
    )

    final_color = st.session_state.get(cp_key, default_color)

    # 实时预览
    st.markdown(
        f'<div style="margin-top:4px;padding:10px;background:{final_color};'
        f'color:#fff;border-radius:6px;font-size:0.85em;text-align:center;'
        f'font-family:monospace;">当前颜色：{final_color}</div>',
        unsafe_allow_html=True
    )

    return final_color


@st.fragment(run_every=5)
def _render_ai_task_status():
    """后台AI学习任务状态区。

    用 fragment 每 5 秒自动局部刷新，替代旧的 while+sleep(3) 阻塞轮询 +
    反复更新 poll_placeholder HTML 的实现 —— 旧实现会在 st.tabs 内引发
    react-dom「removeChild on Node」前端崩溃（DOM 协调冲突）。
    """
    from ai_service import get_ai_service
    ai_svc = get_ai_service()  # ai_service 在页面函数内是局部变量，fragment 里需自行获取单例

    bg_tasks = ai_svc.list_background_tasks()
    running = [t for t in bg_tasks if t['status'] == 'running']
    completed = [t for t in bg_tasks if t['status'] == 'completed']
    failed = [t for t in bg_tasks if t['status'] == 'failed']

    # 运行中：静态横幅（不 sleep 不轮询，交给 fragment 定时刷新）
    for task in running:
        ts = task['created_at'][:19].replace('T', ' ')
        st.markdown(
            f"<div style='padding:4px 8px;border-radius:6px;background:#fff3e0;"
            f"color:#e65100;font-size:13px'>⏳ AI学习进行中...（{ts}，"
            f"本区域每5秒自动刷新）</div>",
            unsafe_allow_html=True
        )

    # 已完成任务：成功绿底 ✅ / 失败红底 ❌（旧实现硬编码绿底导致「学习失败」显示为成功样式）
    for task in completed:
        result = task.get('result') or {}
        ok = bool(result.get('success'))
        msg = str(result.get('message') or task['message'])
        if 'timed out' in msg.lower():
            msg += '（请求超时：请在「总配置」把超时时间调大后重试）'
        ts = task['created_at'][:19].replace('T', ' ')
        bg = '#e8f5e9' if ok else '#ffebee'
        icon = '✅' if ok else '❌'
        fg = '#2e7d32' if ok else '#c62828'
        with st.container():
            c1, c2, _c3 = st.columns([6, 1, 1])
            with c1:
                st.markdown(
                    f"<div style='padding:4px 8px;border-radius:6px;background:{bg};font-size:13px'>"
                    f"{icon} <span style='color:{fg}'>{html_mod.escape(msg)}</span>"
                    f" <span style='opacity:0.5;font-size:11px'>（{ts}）</span></div>",
                    unsafe_allow_html=True
                )
            with c2:
                if st.button("🗑️", key=f"clear_task_{task['task_id']}", help="清除此记录"):
                    ai_svc._background_tasks.pop(task['task_id'], None)
                    st.rerun(scope="fragment")

    # 失败任务
    for task in failed:
        msg = str(task.get('message', '失败'))
        if 'timed out' in msg.lower():
            msg += '（请求超时：请在「总配置」把超时时间调大后重试）'
        with st.container():
            c1, c2, _c3 = st.columns([6, 1, 1])
            with c1:
                st.error(f"❌ {msg}")
            with c2:
                if st.button("🗑️", key=f"clear_fail_{task['task_id']}", help="清除此记录"):
                    ai_svc._background_tasks.pop(task['task_id'], None)
                    st.rerun(scope="fragment")

    # 学习全部结束时全页刷新一次，让下方「已学习知识摘要」同步更新
    if not running and st.session_state.pop('_ai_learn_was_running', False):
        st.rerun(scope="app")
    if running:
        st.session_state['_ai_learn_was_running'] = True

    # 一键清除所有历史任务（仅当没有运行中任务时显示）
    if bg_tasks and not running:
        col_clr1, _col_clr2 = st.columns([1, 4])
        with col_clr1:
            if st.button("🧹 清除所有历史任务", key="clear_all_ai_tasks"):
                ai_svc.cleanup_completed_tasks()
                st.rerun(scope="fragment")

    if bg_tasks:
        st.markdown("---")


# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger('ODB_Diagnosis')

# ==================== 模块热重载（开发辅助） ====================

PROJECT_MODULES = [
    'db_schema',
    'account_manager',
    'config_manager',
    'knowledge_manager',
    'document_manager',
    'task_planner',
    'work_manager',
    'ai_service',
]

def clear_pycache():
    """清除项目 __pycache__ 目录下的 .pyc 文件"""
    import glob as _glob
    app_dir = os.path.dirname(os.path.abspath(__file__))
    pycache_dir = os.path.join(app_dir, '__pycache__')
    removed = 0
    if os.path.exists(pycache_dir):
        for pyc in _glob.glob(os.path.join(pycache_dir, '*.pyc')):
            try:
                os.remove(pyc)
                removed += 1
            except Exception:
                pass
    return removed

def reload_project_modules():
    """
    热重载所有项目模块（包括清除 __pycache__ + importlib.reload）
    然后清除 st.cache_resource 让各个管理器重新实例化
    返回: (reloaded_count, pyc_removed_count, failed_list)
    """
    pyc_removed = clear_pycache()

    reloaded = 0
    failed = []
    # 按依赖顺序重载：基础层 -> 业务层
    for mod_name in PROJECT_MODULES:
        if mod_name in sys.modules:
            try:
                importlib.reload(sys.modules[mod_name])
                reloaded += 1
            except Exception as e:
                failed.append(f"{mod_name}: {e}")

    # 清除 Streamlit 资源缓存，让 @st.cache_resource 装饰的工厂函数下次调用时返回新实例
    try:
        st.cache_resource.clear()
    except Exception:
        pass

    return reloaded, pyc_removed, failed

# ==================== 诊断引擎（纯规则，无AI） ====================

def _safe_set_widget_state(key, value):
    """安全设置widget的session_state值（仅在widget创建前调用有效）"""
    if key not in st.session_state or st.session_state[key] != value:
        st.session_state[key] = value

def _queue_widget_update(key, value):
    """通过延迟更新模式安全修改widget值：写入pending队列，下次rerun前生效"""
    queue = st.session_state.get('_pending_widget_updates', {})
    queue[key] = value
    st.session_state['_pending_widget_updates'] = queue

def _apply_pending_widget_updates():
    """在widget创建前应用所有pending更新"""
    updates = st.session_state.pop('_pending_widget_updates', {})
    for key, value in updates.items():
        st.session_state[key] = value


# ==================== 统一弹窗交互框架 ====================

def queue_toast(message, icon="✅"):
    """跨 rerun 的 toast 队列：弹窗内完成操作后提示不会因刷新丢失"""
    st.session_state['_pending_toasts'] = st.session_state.get('_pending_toasts', []) + [(message, icon)]


def _flush_pending_toasts():
    """在页面渲染早期统一弹出排队的提示"""
    for msg, icon in st.session_state.pop('_pending_toasts', []):
        try:
            st.toast(msg, icon=icon)
        except Exception:
            pass


def modal_confirm(key, title, message, on_confirm=None, *, danger=False,
                  confirm_label="确认", cancel_label="取消", width="small"):
    """统一确认弹窗（原生模态对话框 + 动画过渡）。

    Args:
        key: 唯一标识（用于弹窗内 widget key）
        title: 弹窗标题
        message: 操作提示内容（支持简单换行）
        on_confirm: 点击确认后执行的回调；返回 False 表示校验失败，弹窗保持打开
        danger: 危险操作（红色警示样式）
        confirm_label / cancel_label: 按钮文字
        width: 弹窗宽度 "small" / "large"
    """
    @st.dialog(title, width=width)
    def _dialog():
        if danger:
            st.markdown(f'<div class="odb-modal-danger">⚠️ {message}</div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="odb-modal-info">ℹ️ {message}</div>', unsafe_allow_html=True)

        btn1, btn2 = st.columns(2)
        with btn1:
            if st.button(f"✅ {confirm_label}", key=f"mcfm_yes_{key}",
                         type="primary", use_container_width=True):
                if on_confirm is not None:
                    result = on_confirm()
                    if result is False:
                        return  # 校验失败，保持弹窗打开
                st.rerun()
        with btn2:
            if st.button(f"❌ {cancel_label}", key=f"mcfm_no_{key}", use_container_width=True):
                st.rerun()

    _dialog()


def trigger_confirm(key):
    """兼容旧调用：触发确认弹窗（已由 modal_confirm 统一实现）"""
    st.session_state[f"_confirm_{key}"] = True


def confirm_dialog(key, title, message, *, danger=False, confirm_label="确认",
                   cancel_label="取消", width="small"):
    """兼容旧调用（标志位模式）：统一弹窗确认。

    工作方式：trigger_confirm(key) 设置标志 → confirm_dialog 检测到标志后打开
    原生弹窗 → 用户点击「确认」→ 记录完成标志并刷新 → 下一轮渲染时本函数
    返回 True，页面主流程中的确认后代码块照常执行（保持旧调用语义不变）。
    """
    flag_key = f"_confirm_{key}"
    done_key = f"_confirm_done_{key}"

    if st.session_state.pop(done_key, False):
        return True

    if st.session_state.get(flag_key):
        @st.dialog(title, width=width)
        def _dialog():
            if danger:
                st.markdown(f'<div class="odb-modal-danger">⚠️ {message}</div>', unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="odb-modal-info">ℹ️ {message}</div>', unsafe_allow_html=True)
            b1, b2 = st.columns(2)
            with b1:
                if st.button(f"✅ {confirm_label}", key=f"cfdlg_yes_{key}",
                             type="primary", use_container_width=True):
                    st.session_state[flag_key] = False
                    st.session_state[done_key] = True
                    st.rerun()
            with b2:
                if st.button(f"❌ {cancel_label}", key=f"cfdlg_no_{key}",
                             use_container_width=True):
                    st.session_state[flag_key] = False
                    st.rerun()
        _dialog()
    return None


# 新建账号 / 自定义平台弹窗（账号管理页使用）
def new_account_modal(platform_keys):
    """新建账号弹窗（原生模态对话框）"""
    plat_map = get_all_platforms()

    @st.dialog("➕ 新建账号", width="small")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 账号将用于任务规划与作品管理，创建后可随时编辑</div>',
                    unsafe_allow_html=True)
        a_name = st.text_input("账号名称 *", key="na_name", placeholder="例如：抖音主号-科技解说")
        a_plat = st.selectbox("所属平台 *", list(platform_keys),
                              format_func=lambda x: f"{get_platform_icon(x)} {plat_map.get(x, x)}",
                              key="na_platform")
        a_desc = st.text_area("账号描述", key="na_desc", height=80,
                              placeholder="账号定位、内容方向等（可选）")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 创建账号", type="primary", use_container_width=True, key="na_create"):
                if not a_name.strip():
                    st.error("请输入账号名称")
                    return
                try:
                    account_mgr.create_account(a_name.strip(), a_plat, account_desc=a_desc.strip())
                    queue_toast(f"账号「{a_name.strip()}」创建成功")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as e:
                    st.error(f"创建失败: {e}")
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="na_cancel"):
                st.rerun()
    _dialog()


def new_platform_modal():
    """新增自定义平台弹窗（原生模态对话框）"""
    @st.dialog("➕ 新增自定义平台", width="small")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 自定义平台将出现在账号管理、任务规划等所有平台选择器中</div>',
                    unsafe_allow_html=True)
        p_icon = st.text_input("平台图标（emoji）", value="🎯", key="np_icon")
        p_key = st.text_input("平台标识（英文小写） *", key="np_key", placeholder="例如：weibo").strip()
        p_name = st.text_input("平台名称（中文） *", key="np_name", placeholder="例如：微博").strip()
        fill_ct = st.checkbox("同时填充一套通用内容类型", value=True, key="np_fill_ct")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 创建平台", type="primary", use_container_width=True, key="np_create"):
                if not p_key or not p_name:
                    st.error("平台标识和名称不能为空")
                    return
                if p_key != p_key.lower() or not all(ch.isalnum() or ch == '_' for ch in p_key):
                    st.error("平台标识只能包含小写字母、数字和下划线")
                    return
                result = account_mgr.create_custom_platform(p_key, p_name, icon=p_icon.strip() or '🎯')
                if result is None:
                    st.error(f"创建失败：平台标识 `{p_key}` 已存在")
                    return
                if fill_ct:
                    _do_fill_platform_ct(p_key, p_name, "通用短视频")
                queue_toast(f"平台「{p_name}」创建成功")
                st.cache_data.clear()
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="np_cancel"):
                st.rerun()
    _dialog()


def _do_fill_platform_ct(platform_key, platform_name, template="通用短视频"):
    """为平台填充一套通用内容类型（弹窗回调）"""
    try:
        if template == "通用图文":
            cts = [('图文笔记', '图文形式的内容笔记'), ('种草推荐', '产品种草与推荐'),
                   ('合集盘点', '多内容合集盘点')]
        else:
            cts = [('口播视频', '真人口播类视频'), ('剧情视频', '短剧情类视频'),
                   ('图文视频', '图集轮播类视频')]
        n = 0
        for name, desc in cts:
            config_mgr.create_content_type(platform_key, name, desc)
            n += 1
        queue_toast(f"已为「{platform_name}」填充 {n} 个通用内容类型")
        st.cache_data.clear()
    except Exception as e:
        queue_toast(f"填充内容类型失败: {e}", icon="❌")


def _do_delete_platform(platform_key, platform_name):
    """删除自定义平台（弹窗回调）"""
    ok = account_mgr.delete_custom_platform(platform_key)
    if ok:
        queue_toast(f"已删除自定义平台「{platform_name}」", icon="🗑️")
    else:
        queue_toast("删除失败：可能有账号正在使用该平台，请先迁移或删除相关账号", icon="❌")
    st.cache_data.clear()


def _do_delete_content_type(ct_id):
    """删除内容类型（弹窗回调）"""
    try:
        config_mgr.delete_content_type(ct_id)
        queue_toast("内容类型已删除", icon="🗑️")
        st.cache_data.clear()
    except Exception as e:
        queue_toast(f"删除失败: {e}", icon="❌")


AI_TEMPLATE_DEFAULTS = {
    'openai': {'api_provider': 'openai', 'api_base': 'https://api.openai.com/v1', 'model_name': 'gpt-4o-mini'},
    'deepseek': {'api_provider': 'deepseek', 'api_base': 'https://api.deepseek.com/v1', 'model_name': 'deepseek-chat'},
    'zhipu': {'api_provider': 'zhipu', 'api_base': 'https://open.bigmodel.cn/api/paas/v4', 'model_name': 'glm-4-flash'},
}


def _do_apply_ai_template(provider):
    """应用AI快速配置模板（弹窗回调，保留当前 API Key）"""
    tpl = AI_TEMPLATE_DEFAULTS.get(provider)
    if not tpl:
        queue_toast(f"未知模板: {provider}", icon="❌")
        return
    current = load_ai_config()
    new_config = {
        'api_provider': tpl['api_provider'],
        'api_base': tpl['api_base'],
        'model_name': tpl['model_name'],
        'temperature': 0.1,
        'max_tokens': 2000,
        'timeout': 30,
        'retry_count': 2,
        'retry_delay': 1.0,
        'embedding_model': current.get('embedding_model', 'text-embedding-3-small')
    }
    if save_ai_config(new_config):
        get_ai_service().reload_config()
        queue_toast(f"已应用 {tpl['model_name']} 模板")
    else:
        queue_toast("模板应用失败", icon="❌")


# ==================== 通用表单弹窗（账号/任务/知识/文档/分类/配置） ====================

def edit_account_modal(acc):
    """编辑账号弹窗（原生模态对话框）"""
    plat_map = get_all_platforms()

    @st.dialog(f"✏️ 编辑账号", width="small")
    def _dialog():
        st.markdown(f'<div class="odb-modal-info">ℹ️ 正在编辑账号 #{acc["id"]}（{plat_map.get(acc["platform"], acc["platform"])}），创建于 {str(acc["created_at"])[:10]}</div>',
                    unsafe_allow_html=True)
        a_name = st.text_input("账号名称 *", value=acc['account_name'], key="ea_name")
        a_desc = st.text_area("账号描述", value=acc['account_desc'] or '', height=80,
                              placeholder="账号定位、内容方向等（可选）", key="ea_desc")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("💾 保存修改", type="primary", use_container_width=True, key="ea_save"):
                if not a_name.strip():
                    st.error("请输入账号名称")
                    return
                account_mgr.update_account(acc['id'], account_name=a_name.strip(), account_desc=a_desc.strip())
                queue_toast(f"账号「{a_name.strip()}」已更新")
                st.cache_data.clear()
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="ea_cancel"):
                st.rerun()
    _dialog()


def new_task_modal(account_options, accounts, start_date_str):
    """新建任务弹窗（原生模态对话框；支持从选题库跳转预关联）"""
    @st.dialog("➕ 新建任务", width="large")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 任务将创建到当前筛选日期下；关联选题后，产出的作品会自动继承选题信息，形成选题→任务→作品闭环</div>',
                    unsafe_allow_html=True)

        # 账号选择（弹窗内、form 外部，随选择实时联动）
        col1, col2 = st.columns(2)
        with col1:
            account_id = st.selectbox("关联账号", list(account_options.keys()),
                                      format_func=lambda x: account_options.get(x, "无"),
                                      key="task_account")
        with col2:
            try:
                aid = int(account_id)
            except (TypeError, ValueError):
                aid = account_id
            platform_of_account = ''
            platform_label = ''
            for a in accounts:
                if a['id'] == aid:
                    platform_of_account = a['platform']
                    platform_label = a.get('platform_label', platform_of_account)
                    break
            if not platform_of_account:
                st.error(f"❌ 找不到账号 ID={aid}（类型: {type(aid).__name__}）")

        # 实时查库获取内容类型
        platform_cts = config_mgr.get_content_types(platform_of_account)

        if platform_cts:
            _ct_key = f"task_ct_{platform_of_account}_{aid}"
            _prev_ct_key = f"task_prev_ct_{platform_of_account}_{aid}"
            ct_c1, ct_c2 = st.columns(2)
            with ct_c1:
                ct_id = st.selectbox("作品类型", [ct['id'] for ct in platform_cts],
                                     format_func=lambda x: next((ct['type_name'] for ct in platform_cts if ct['id'] == x), ""),
                                     key=_ct_key)
            with ct_c2:
                prev_ct_id = st.selectbox("上一个作品类型（可选）", [0] + [ct['id'] for ct in platform_cts],
                                          format_func=lambda x: "无" if x == 0 else next((ct['type_name'] for ct in platform_cts if ct['id'] == x), ""),
                                          key=_prev_ct_key)
            st.caption(f"🔍 平台：{platform_label}（`{platform_of_account}`），共 {len(platform_cts)} 个内容类型")
        else:
            ct_id = st.selectbox(
                "作品类型",
                [None],
                format_func=lambda x: "（该平台暂未配置内容类型，可留空）",
                key=f"task_ct_empty_{platform_of_account}"
            )
            prev_ct_id = 0
            st.caption(f"💡 平台「{platform_label}」（`{platform_of_account}`）尚未配置内容类型，请到【⚙️ 总配置 → 🎨 内容类型】添加")

        # 选题关联（支持从选题库「生成任务」跳转预选）
        _all_topics = topic_mgr.get_all_topics()
        _topic_opts = {0: '（不关联选题）'}
        for _t in _all_topics:
            _lbl = f"💡 {_t['title']}"
            if _t.get('platform'):
                _lbl += f" [{_t['platform']}]"
            if _t.get('status') == 'published':
                _lbl += " ✅"
            _topic_opts[_t['id']] = _lbl
        _topic_keys = list(_topic_opts.keys())
        _pending_topic = st.session_state.pop('pending_task_topic_id', None)
        if _pending_topic is not None and _pending_topic in _topic_keys:
            st.session_state['task_topic_sel'] = _pending_topic
        if len(_topic_keys) > 1:
            task_topic_id = st.selectbox("🔗 关联选题（可选）", _topic_keys,
                                         format_func=lambda x: _topic_opts.get(x, str(x)),
                                         key="task_topic_sel",
                                         help="关联选题后，本任务产出的作品将自动继承选题信息，实现选题→任务→作品闭环")
        else:
            task_topic_id = 0
            st.caption("💡 选题库暂无选题，可先到【💡 选题库】添加选题后在此关联")

        with st.form("new_task_form"):
            col1, col2, col3 = st.columns([3, 1, 1])
            with col1:
                nt_name = st.text_input("任务名称", placeholder="如：发布3条抖音视频")
            with col2:
                nt_qty = st.number_input("计划数量", min_value=1, value=1)
            with col3:
                nt_priority = st.selectbox("优先级", [0, 1, 2], format_func=lambda x: ["普通", "重要", "紧急"][x])

            nt_desc = st.text_area("任务描述（可选）")

            # 截止时间：日期 + 时 + 分 分开设置（不受15分钟间隔限制）
            now_dt = datetime.now()
            dl_c1, dl_c2, dl_c3, dl_c4 = st.columns([2, 1, 1, 2])
            with dl_c1:
                nt_deadline_date = st.date_input("截止日期", value=date.today(), key="nt_dl_date")
            with dl_c2:
                nt_dl_hour = st.number_input("时", min_value=0, max_value=23, value=now_dt.hour, key="nt_dl_hour")
            with dl_c3:
                nt_dl_minute = st.number_input("分", min_value=0, max_value=59, value=now_dt.minute, key="nt_dl_minute")
            with dl_c4:
                override_past = st.checkbox("允许过去时间", key="nt_dl_override", value=False, help="特殊情况可勾选")

            nt_deadline = f"{nt_deadline_date} {nt_dl_hour:02d}:{nt_dl_minute:02d}:00"
            deadline_dt = datetime.combine(nt_deadline_date, datetime.strptime(f"{nt_dl_hour:02d}:{nt_dl_minute:02d}:00", "%H:%M:%S").time())
            is_past = deadline_dt < datetime.now()
            if is_past and not override_past:
                st.warning(f"⚠️ 截止时间 {nt_deadline} 已过去，请调整或勾选允许过去时间")
            elif is_past and override_past:
                st.info(f"⚠️ 已允许设置过去时间：{nt_deadline}")

            # 提前提醒
            rm_c1, rm_c2 = st.columns(2)
            with rm_c1:
                nt_remind_val = st.number_input("提前提醒时长", min_value=0, value=30, key="nt_remind_val", help="设为0则不提醒")
            with rm_c2:
                nt_remind_unit = st.selectbox("提醒单位", ["分钟", "小时", "天"], key="nt_remind_unit")

            if st.form_submit_button("✅ 创建任务", type="primary", use_container_width=True):
                if not nt_name.strip():
                    st.error("请输入任务名称")
                    return
                if is_past and not override_past:
                    st.error("截止时间不能为过去时间，请调整或勾选允许过去时间")
                    return
                prev_id = prev_ct_id if prev_ct_id != 0 else None
                ct_val = ct_id if (platform_cts and ct_id is not None) else None
                now_time = datetime.now().strftime("%H:%M:%S")
                tid = task_planner.create_task(
                    plan_date=start_date_str, task_name=nt_name.strip(),
                    plan_quantity=nt_qty, account_id=aid,
                    content_type_id=ct_val, previous_content_type_id=prev_id,
                    publish_time=now_time, task_description=nt_desc.strip(),
                    priority=nt_priority,
                    deadline=nt_deadline,
                    topic_id=task_topic_id if task_topic_id else None
                )
                if tid:
                    # 选题→任务联动：关联后同步选题状态为「已规划」
                    if task_topic_id:
                        try:
                            topic_mgr.update_topic(task_topic_id, status='planned')
                        except Exception:
                            pass
                        queue_toast("任务创建成功！已关联选题（选题状态 → 已规划）")
                    else:
                        queue_toast("任务创建成功")
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.error("任务创建失败，请检查账号与日期是否有效")
    _dialog()


def new_knowledge_modal():
    """新增知识弹窗（原生模态对话框）"""
    @st.dialog("➕ 新增知识", width="large")
    def _dialog():
        plat_map = get_all_platforms()
        col1, col2 = st.columns(2)
        with col1:
            kb_cats = knowledge_mgr.get_categories()
            nk_cat = st.selectbox("分类", kb_cats if kb_cats else ["其他"], key="new_kb_cat")
            nk_title = st.text_input("标题 *", key="new_kb_title")
        with col2:
            nk_platform = st.selectbox("适用平台", list(plat_map.keys()) + [""],
                                       format_func=lambda x: plat_map.get(x, "全部平台") if x else "全部平台",
                                       key="new_kb_plat")
            nk_priority = st.selectbox("优先级", [0, 1, 2, 3], format_func=lambda x: ["普通", "重要", "核心", "置顶"][x],
                                       key="new_kb_pri")
        nk_content = st.text_area("详细内容", height=150, key="new_kb_content")

        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 添加", type="primary", use_container_width=True, key="nk_save"):
                if not nk_title.strip():
                    st.error("请输入标题")
                    return
                kid = knowledge_mgr.create_knowledge(
                    category=nk_cat, title=nk_title.strip(),
                    content=nk_content, platform=nk_platform,
                    priority=nk_priority
                )
                if kid:
                    queue_toast("知识条目添加成功")
                    st.cache_data.clear()
                    st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="nk_cancel"):
                st.rerun()
    _dialog()


def edit_knowledge_modal(item):
    """编辑知识条目弹窗（原生模态对话框）"""
    @st.dialog(f"✏️ 编辑知识 #{item['id']}", width="large")
    def _dialog():
        st.markdown(f'<div class="odb-modal-info">ℹ️ 正在编辑知识条目「{item["title"]}」（创建于 {str(item["created_at"])[:10]}）</div>',
                    unsafe_allow_html=True)
        ec1, ec2 = st.columns(2)
        with ec1:
            cat_list = knowledge_mgr.get_categories()
            if not cat_list:
                cat_list = ["其他"]
            orig_cat = item['category']
            cat_idx = cat_list.index(orig_cat) if orig_cat in cat_list else 0
            e_category = st.selectbox("分类", cat_list, index=cat_idx, key=f"edit_cat_{item['id']}")
            e_title = st.text_input("标题", value=item['title'], key=f"edit_title_{item['id']}")
        with ec2:
            plat_options = list(get_all_platforms().keys()) + [""]
            orig_plat = item['platform']
            plat_idx = plat_options.index(orig_plat) if orig_plat in plat_options else len(plat_options) - 1
            e_platform = st.selectbox("适用平台", plat_options, index=plat_idx,
                                      format_func=lambda x: get_all_platforms().get(x, "全部平台") if x else "全部平台",
                                      key=f"edit_plat_{item['id']}")
            orig_pri = item['priority']
            pri_idx = orig_pri if orig_pri in [0, 1, 2, 3] else 0
            e_priority = st.selectbox("优先级", [0, 1, 2, 3], index=pri_idx,
                                      format_func=lambda x: ["普通", "重要", "核心", "置顶"][x],
                                      key=f"edit_pri_{item['id']}")
        e_content = st.text_area("详细内容", value=item['content'], height=150, key=f"edit_content_{item['id']}")
        e_enabled = st.selectbox("状态", [1, 0], format_func=lambda x: "启用" if x else "禁用",
                                 index=0 if item['is_enabled'] else 1,
                                 key=f"edit_enabled_{item['id']}")

        c1, c2 = st.columns(2)
        with c1:
            if st.button("💾 保存", type="primary", use_container_width=True, key=f"ekb_save_{item['id']}"):
                if not e_title.strip():
                    st.error("标题不能为空")
                    return
                knowledge_mgr.update_knowledge(item['id'], category=e_category, title=e_title.strip(),
                                               content=e_content, platform=e_platform,
                                               priority=e_priority, is_enabled=e_enabled)
                queue_toast("知识条目已更新")
                st.cache_data.clear()
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key=f"ekb_cancel_{item['id']}"):
                st.rerun()
    _dialog()


def upload_document_modal():
    """上传文档弹窗（多文件批量上传 + 重复检测 + 大小预检 + 快捷标签）"""
    @st.dialog("📤 上传文档", width="large")
    def _dialog():
        import hashlib
        st.markdown(
            f'<div class="odb-modal-info">ℹ️ 支持格式：{", ".join(ALLOWED_EXTENSIONS)}；'
            f'单文件 ≤ {MAX_FILE_SIZE / 1024 / 1024:.0f}MB；'
            f'可按住 Ctrl / Shift 同时选择多个文件批量上传</div>',
            unsafe_allow_html=True)
        uploaded_files = st.file_uploader(
            "选择文档文件（可多选）",
            type=list(ALLOWED_EXTENSIONS),
            accept_multiple_files=True,
            help=f"支持 {', '.join(ALLOWED_EXTENSIONS)} 格式，可一次选择多个文件",
            key="ud_file"
        )

        if uploaded_files:
            # ① 格式校验
            valid_files = []
            invalid_names = []
            for uf in uploaded_files:
                ext = os.path.splitext(uf.name)[1].lower()
                if ext not in ALLOWED_EXTENSIONS:
                    invalid_names.append(uf.name)
                else:
                    valid_files.append(uf)
            if invalid_names:
                st.error(f"⚠️ {len(invalid_names)} 个文件格式不支持，已跳过：{'、'.join(invalid_names)}")

            # ② 大小预检
            oversize_names = []
            if MAX_FILE_SIZE > 0:
                sized_ok = []
                for uf in valid_files:
                    if len(uf.getvalue()) > MAX_FILE_SIZE:
                        oversize_names.append(f"{uf.name}（{len(uf.getvalue()) / 1024 / 1024:.1f}MB）")
                    else:
                        sized_ok.append(uf)
                valid_files = sized_ok
                if oversize_names:
                    st.error(f"⚠️ {len(oversize_names)} 个文件超过 "
                             f"{MAX_FILE_SIZE / 1024 / 1024:.0f}MB 大小限制，已跳过：{'、'.join(oversize_names)}")

            # ③ 重复检测：与库内同名 + 批内同 MD5（同名同内容同库文件也判重）
            dup_names = []
            skip_dup = True
            if valid_files:
                existing = doc_mgr.get_documents_by_names([uf.name for uf in valid_files])
                existing_map = {d['file_name']: d for d in existing}
                batch_md5 = {}
                for uf in valid_files:
                    md5 = hashlib.md5(uf.getvalue()).hexdigest()
                    if uf.name in existing_map:
                        dup_names.append(uf.name)          # 与库内文件同名
                    elif md5 in batch_md5.values():
                        dup_names.append(uf.name)          # 与本批其他文件内容重复
                    else:
                        batch_md5[uf.name] = md5
                dup_names = sorted(set(dup_names))
                if dup_names:
                    st.warning(f"🔁 检测到 {len(dup_names)} 个重复文件：{'、'.join(dup_names)}")
                    skip_dup = st.checkbox("跳过重复文件（取消勾选则强制重复上传）",
                                           value=True, key="ud_skip_dup")
                    if skip_dup:
                        valid_files = [uf for uf in valid_files if uf.name not in dup_names]

            if valid_files:
                st.success(f"✅ 待上传 {len(valid_files)} 个文件"
                           f"（共 {sum(len(uf.getvalue()) for uf in valid_files) / 1024:.1f}KB）："
                           f"{'、'.join(uf.name for uf in valid_files[:5])}"
                           f"{' 等' if len(valid_files) > 5 else ''}")

                uc1, uc2, uc3 = st.columns(3)
                with uc1:
                    doc_cats = knowledge_mgr.get_categories()
                    doc_cat = st.selectbox("分类", doc_cats if doc_cats else ["其他"], key="doc_cat")
                with uc2:
                    doc_plat = st.selectbox("适用平台", [""] + list(get_all_platforms().keys()),
                                            format_func=lambda x: "全部平台" if not x else get_all_platforms().get(x, x),
                                            key="doc_plat")
                with uc3:
                    doc_desc = st.text_input("描述（可选，应用到全部）", key="doc_desc")

                # ---------- 标签区：常用推荐 + 预设勾选 + 快捷输入 ----------
                _preset_pool = doc_mgr.list_tag_pool(include_from_docs=True)
                _pool_color_map = {t['tag_name']: t['color'] for t in _preset_pool}
                _pool_names = [t['tag_name'] for t in _preset_pool]

                # 🔥 常用标签推荐（按使用次数 Top5，点击即加入）
                _hot = sorted([t for t in _preset_pool if t.get('usage_count', 0) > 0],
                              key=lambda t: -t['usage_count'])[:5]
                if _hot:
                    st.markdown("##### 🔥 常用标签推荐")
                    hot_cols = st.columns(len(_hot))
                    for col, ht in zip(hot_cols, _hot):
                        with col:
                            def _quick_add(name=ht['tag_name']):
                                cur = st.session_state.get("ud_added_tags", [])
                                if name not in cur:
                                    st.session_state["ud_added_tags"] = cur + [name]
                            st.button(f"🔥 {ht['tag_name']} ×{ht['usage_count']}",
                                      key=f"ud_hot_{ht['tag_name']}",
                                      on_click=_quick_add, use_container_width=True)

                # 预设标签网格（按使用次数排序，显示 ×次数）
                st.markdown("##### 🏷️ 预设标签（点击勾选可多选）")
                if _preset_pool:
                    _sel_tags = _render_tag_checkbox_grid(
                        _preset_pool, key_prefix="ud_cb", cols_per_row=4
                    )
                else:
                    _sel_tags = []
                    st.caption("💡 暂无预设标签，可到「知识库 → 🏷️ 标签管理」创建，或直接手动输入")

                # 手动快捷输入（自动补全 + 回车添加 + chip 删除）
                _quick_tags = _render_quick_tag_input("ud", _pool_names)

                # 合并去重：预设勾选 + 手动添加
                doc_tags_parts = list(dict.fromkeys(list(_sel_tags) + list(_quick_tags)))
                doc_tags = ', '.join(doc_tags_parts) if doc_tags_parts else ''
                if doc_tags_parts:
                    _tags_html = " ".join(
                        f'<span style="background:{_pool_color_map.get(t, "#1565c0")}1A;'
                        f'color:{_pool_color_map.get(t, "#1565c0")};'
                        f'border:1px solid {_pool_color_map.get(t, "#1565c0")}40;'
                        f'padding:2px 8px;border-radius:10px;font-size:0.8em;">{t}</span>'
                        for t in doc_tags_parts
                    )
                    st.html(f'<div style="margin:4px 0 8px 0;color:#888;">'
                            f'将应用标签（{len(doc_tags_parts)}）：{_tags_html}</div>')

                if st.button(f"🚀 上传全部 {len(valid_files)} 个文档", type="primary",
                             use_container_width=True, key="ud_upload"):
                    ok_names, fail_msgs = [], []
                    progress = st.progress(0.0, text=f"正在上传 0/{len(valid_files)}...")
                    for idx, uf in enumerate(valid_files):
                        try:
                            doc_id = doc_mgr.upload_document(
                                file_name=uf.name,
                                file_data=uf.getvalue(),
                                category=doc_cat,
                                platform=doc_plat,
                                description=doc_desc,
                                tags=doc_tags
                            )
                            if doc_id:
                                ok_names.append(uf.name)
                            else:
                                fail_msgs.append(f"{uf.name}: 上传失败")
                        except Exception as e:
                            fail_msgs.append(f"{uf.name}: {str(e)}")
                        progress.progress((idx + 1) / len(valid_files),
                                          text=f"正在上传 {idx + 1}/{len(valid_files)}：{uf.name}")
                    progress.empty()

                    # ---------- 结果反馈 ----------
                    if ok_names:
                        st.success(f"✅ 成功上传 {len(ok_names)} 个文档：\n"
                                   + "\n".join(f"- {n}" for n in ok_names))
                    if skip_dup and dup_names:
                        st.info(f"⏭️ 已跳过 {len(dup_names)} 个重复文件：{'、'.join(dup_names)}")
                    if fail_msgs:
                        st.error("❌ 以下文件上传失败：\n" + "\n".join(f"- {m}" for m in fail_msgs))
                    if ok_names:
                        queue_toast(f"成功上传 {len(ok_names)} 个文档"
                                    + (f"，{len(fail_msgs)} 个失败" if fail_msgs else "")
                                    + (f"，跳过 {len(dup_names)} 个重复" if (skip_dup and dup_names) else ""))
                        time.sleep(1.2)
                        st.rerun()
            elif invalid_names or oversize_names or (skip_dup and dup_names):
                pass  # 均为格式/大小/重复被跳过，上方已给出对应提示
            else:
                st.caption("💡 请先选择文件，再填写分类、平台与标签信息")
        else:
            st.caption("💡 请先选择文件，再填写分类、平台与标签信息")

        c1, c2 = st.columns(2)
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="ud_cancel"):
                st.rerun()
    _dialog()


def edit_document_modal(doc):
    """编辑文档信息弹窗（原生模态对话框）"""
    @st.dialog(f"✏️ 编辑文档信息", width="large")
    def _dialog():
        st.markdown(f'<div class="odb-modal-info">ℹ️ 正在编辑「{doc["file_name"]}」的元数据（文件内容不变）</div>',
                    unsafe_allow_html=True)
        et_col1, et_col2 = st.columns(2)
        with et_col1:
            doc_cats = knowledge_mgr.get_categories()
            orig_cat = doc['category']
            cat_idx = doc_cats.index(orig_cat) if orig_cat in doc_cats else 0
            e_category = st.selectbox("分类", doc_cats if doc_cats else ["其他"],
                                      index=cat_idx, key=f"edit_doc_cat_{doc['id']}")
        with et_col2:
            plat_options = list(get_all_platforms().keys()) + [""]
            orig_plat = doc['platform'] or ""
            plat_idx = plat_options.index(orig_plat) if orig_plat in plat_options else len(plat_options) - 1
            e_platform = st.selectbox("适用平台", plat_options, index=plat_idx,
                                      format_func=lambda x: get_all_platforms().get(x, "全部平台") if x else "全部平台",
                                      key=f"edit_doc_plat_{doc['id']}")
        e_desc = st.text_input("描述", value=doc.get('description', ''), key=f"edit_doc_desc_{doc['id']}")

        # 标签：预设池 checkbox 网格（常用优先） + 快捷输入（自动补全/回车/chip）
        _cur_tags = _split_tags(doc.get('tags', ''))
        _preset_pool = doc_mgr.list_tag_pool(include_from_docs=True)
        _preset_names = [t['tag_name'] for t in _preset_pool]
        _pool_color_map = {t['tag_name']: t['color'] for t in _preset_pool}
        _ed_prefix = f"ed_{doc['id']}"
        if _preset_pool:
            # 预设多选默认值：当前文档已有的、且在预设池中的标签
            _initial_sel = [t for t in _cur_tags if t in _preset_names]
            st.markdown("##### 🏷️ 预设标签（点击勾选可多选）")
            _sel_tags = _render_tag_checkbox_grid(
                _preset_pool, key_prefix=f"ed_cb_{doc['id']}",
                default_selected=_initial_sel, cols_per_row=4
            )
            # 快捷输入默认值：当前文档已有的、不在预设池中的标签
            _initial_custom = [t for t in _cur_tags if t not in _preset_names]
            _quick_tags = _render_quick_tag_input(
                _ed_prefix, _preset_names, default_added=_initial_custom
            )
            e_tags_parts = list(dict.fromkeys(list(_sel_tags) + list(_quick_tags)))
        else:
            _sel_tags = []
            _quick_tags = _render_quick_tag_input(
                _ed_prefix, [], default_added=_cur_tags
            )
            e_tags_parts = list(_quick_tags)

        e_tags = ', '.join(e_tags_parts) if e_tags_parts else ''
        if e_tags_parts:
            _tags_html = " ".join(
                f'<span style="background:{_pool_color_map.get(t, "#1565c0")}1A;'
                f'color:{_pool_color_map.get(t, "#1565c0")};'
                f'border:1px solid {_pool_color_map.get(t, "#1565c0")}40;'
                f'padding:2px 8px;border-radius:10px;font-size:0.8em;">{t}</span>'
                for t in e_tags_parts
            )
            st.html(f'<div style="margin:4px 0 8px 0;color:#888;">'
                    f'将保存标签（{len(e_tags_parts)}）：{_tags_html}</div>')

        c1, c2 = st.columns(2)
        with c1:
            if st.button("💾 保存修改", type="primary", use_container_width=True, key=f"ed_save_{doc['id']}"):
                doc_mgr.update_document(doc['id'], category=e_category, platform=e_platform,
                                        description=e_desc, tags=e_tags)
                queue_toast("文档信息已更新")
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key=f"ed_cancel_{doc['id']}"):
                st.rerun()
    _dialog()


def new_category_modal():
    """新增知识分类弹窗（原生模态对话框）"""
    @st.dialog("➕ 新增分类", width="small")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 分类将出现在知识与文档的选择器中，便于归类管理</div>',
                    unsafe_allow_html=True)
        new_cat_name = st.text_input("分类名称 *", key="new_cat_name", placeholder="例如：爆款文案")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 添加分类", type="primary", use_container_width=True, key="nc_save"):
                if not new_cat_name.strip():
                    st.error("请输入分类名称")
                    return
                result = knowledge_mgr.create_category(new_cat_name.strip())
                if result:
                    queue_toast(f"分类「{new_cat_name.strip()}」添加成功")
                    st.rerun()
                else:
                    st.error(f"分类「{new_cat_name.strip()}」已存在或添加失败")
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="nc_cancel"):
                st.rerun()
    _dialog()


def new_content_type_modal(platform_key, platform_name):
    """新增内容类型弹窗（原生模态对话框）"""
    @st.dialog(f"➕ 新增内容类型（{platform_name}）", width="small")
    def _dialog():
        st.markdown(f'<div class="odb-modal-info">ℹ️ 新类型将出现在平台 `{platform_key}` 的任务规划与选题库选择器中</div>',
                    unsafe_allow_html=True)
        new_ct_name = st.text_input("类型名称 *", key=f"new_ct_name_{platform_key}", placeholder="例如：口播视频")
        new_ct_desc = st.text_input("类型描述", key=f"new_ct_desc_{platform_key}", placeholder="一句话说明（可选）")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 添加", type="primary", use_container_width=True, key=f"nct_save_{platform_key}"):
                if not new_ct_name.strip():
                    st.error("请输入类型名称")
                    return
                config_mgr.create_content_type(platform_key, new_ct_name.strip(), new_ct_desc)
                queue_toast(f"内容类型「{new_ct_name.strip()}」已添加")
                st.cache_data.clear()
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key=f"nct_cancel_{platform_key}"):
                st.rerun()
    _dialog()


def new_metric_modal(platform_key, platform_name):
    """新增平台指标弹窗（原生模态对话框）"""
    @st.dialog(f"➕ 新增指标（{platform_name}）", width="large")
    def _dialog():
        st.markdown(f'<div class="odb-modal-info">ℹ️ 为平台 `{platform_key}` 添加数据输入字段；禁用后字段将在作品录入和诊断中隐藏</div>',
                    unsafe_allow_html=True)
        nm1, nm2, nm3 = st.columns([1, 1, 1])
        with nm1:
            nm_key = st.text_input("🔑 字段Key（英文） *", placeholder="如: favorite_count",
                                   help="英文标识，用于数据存储，不可修改", key=f"nm_key_{platform_key}")
        with nm2:
            nm_label = st.text_input("📊 指标名称（中文） *", placeholder="如: 收藏数",
                                     help="用户看到的显示名称", key=f"nm_label_{platform_key}")
        with nm3:
            nm_type = st.selectbox("📋 类型", ["number", "percent", "text"],
                                   format_func=lambda x: {"number": "数字", "percent": "百分比(%)", "text": "文本"}.get(x, x),
                                   key=f"nm_type_{platform_key}")
        nm4, nm5 = st.columns([2, 1])
        with nm4:
            nm_placeholder = st.text_input("💬 占位提示（可选）", placeholder="如: 请输入收藏数",
                                           key=f"nm_ph_{platform_key}")
        with nm5:
            nm_judge = st.checkbox("🎯 参与判定", value=True,
                                   help="AI诊断时是否将该指标纳入判断", key=f"nm_judge_{platform_key}")

        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 创建指标", type="primary", use_container_width=True, key=f"nm_save_{platform_key}"):
                if not nm_key.strip():
                    st.error("请输入字段Key（英文）")
                    return
                if not nm_label.strip():
                    st.error("请输入指标名称（中文）")
                    return
                mid = config_mgr.create_metric(
                    platform=platform_key,
                    metric_key=nm_key.strip(),
                    metric_label=nm_label.strip(),
                    metric_type=nm_type,
                    is_enabled=1,
                    is_judge_active=1 if nm_judge else 0,
                    placeholder=nm_placeholder.strip()
                )
                if mid:
                    queue_toast(f"指标「{nm_label.strip()}」创建成功")
                    st.rerun()
                else:
                    st.error("创建失败，该字段Key在当前平台可能已存在")
        with c2:
            if st.button("❌ 取消", use_container_width=True, key=f"nm_cancel_{platform_key}"):
                st.rerun()
    _dialog()


DIAGNOSIS_THRESHOLDS = {
    'douyin': {'initial_pool': 500, 'completion_rate_excellent': 30, 'completion_rate_good': 20},
    'xiaohongshu': {'initial_pool': 200, 'collection_like_ratio_excellent': 0.8, 'collection_like_ratio_good': 0.4},
    'wechat_video': {'initial_pool': 300, 'completion_rate_excellent': 40, 'completion_rate_good': 25}
}

SIGNAL_COLORS = {'green': '#27ae60', 'yellow': '#f39c12', 'red': '#e74c3c'}
SIGNAL_LABELS = {'green': '🟢 绿灯', 'yellow': '🟡 黄灯', 'red': '🔴 红灯'}
SIGNAL_ACTIONS = {
    'green': ['全力加码，复制选题', '调整发布时间测试', '同步分发矩阵账号'],
    'yellow': ['优化开头前3秒', '调整视频节奏', '更换封面标题'],
    'red': ['更换内容方向', '重新定调账号标签', '更换内容形式']
}


def diagnose_work(platform, raw_data):
    """
    纯规则诊断函数（无AI参与）
    返回: dict(signal, conclusion, reason, action, debug_log)
    """
    t = DIAGNOSIS_THRESHOLDS.get(platform, DIAGNOSIS_THRESHOLDS['douyin'])
    signal = 'red'
    conclusion = '未达标'
    reason = ''
    action = ''
    debug_log = []

    if platform == 'douyin':
        play = raw_data.get('play_count', 0)
        comp = raw_data.get('completion_rate', 0)
        like = raw_data.get('like_count', 0)

        debug_log.append(f"播放量={play} (阈值≥{t['initial_pool']})")
        debug_log.append(f"完播率={comp}% (优秀≥{t['completion_rate_excellent']}%, 合格≥{t['completion_rate_good']}%)")

        if play < t['initial_pool']:
            signal, conclusion, reason, action = 'red', '未突破初始流量池', f'播放量{play} < 500', '更换内容方向'
        elif comp >= t['completion_rate_excellent']:
            signal, conclusion, reason, action = 'green', '内容极佳', f'完播率{comp}%远超30%基准', '全力加码，复制选题'
        elif comp >= t['completion_rate_good']:
            signal, conclusion, reason, action = 'yellow', '内容合格', f'完播率{comp}%达到20%基准', '优化细节，调整开头'
        else:
            signal, conclusion, reason, action = 'red', '需大幅优化', f'完播率{comp}%低于20%', '重新设计开头和节奏'

    elif platform == 'xiaohongshu':
        view = raw_data.get('view_count', 0)
        coll = raw_data.get('collection_count', 0)
        like = raw_data.get('like_count', 0)
        ratio = (coll / like) if like > 0 else 0

        debug_log.append(f"浏览量={view} (阈值≥{t['initial_pool']})")
        debug_log.append(f"收藏/点赞比={ratio:.2f} (优秀≥{t['collection_like_ratio_excellent']}, 合格≥{t['collection_like_ratio_good']})")

        if view < t['initial_pool']:
            signal, conclusion, reason, action = 'red', '未突破初始流量池', f'浏览量{view} < 200', '优化封面和标题'
        elif like > 0 and ratio >= t['collection_like_ratio_excellent']:
            signal, conclusion, reason, action = 'green', '干货优质', f'收藏/点赞比{ratio:.1f}远超0.8', '保持风格，持续输出'
        elif like > 0 and ratio >= t['collection_like_ratio_good']:
            signal, conclusion, reason, action = 'yellow', '内容合格', f'收藏/点赞比{ratio:.1f}达到0.4', '提升干货价值'
        else:
            signal, conclusion, reason, action = 'red', '干货不足', '收藏率过低', '增加实用信息量'

    elif platform == 'wechat_video':
        play = raw_data.get('play_count', 0)
        comp = raw_data.get('completion_rate', 0)
        share = raw_data.get('share_count', 0)

        debug_log.append(f"播放量={play} (阈值≥{t['initial_pool']})")
        debug_log.append(f"完播率={comp}% (优秀≥{t['completion_rate_excellent']}%, 合格≥{t['completion_rate_good']}%)")

        if play < t['initial_pool']:
            signal, conclusion, reason, action = 'red', '未突破初始流量池', f'播放量{play} < 300', '优化开头和封面'
        elif comp >= t['completion_rate_excellent']:
            signal, conclusion, reason, action = 'green', '内容极佳', f'完播率{comp}%远超40%基准', '加码推广'
        elif comp >= t['completion_rate_good']:
            signal, conclusion, reason, action = 'yellow', '内容合格', f'完播率{comp}%达到25%基准', '优化节奏和社交属性'
        else:
            signal, conclusion, reason, action = 'red', '需优化', f'完播率{comp}%低于25%', '重新设计内容结构'

    return {
        'signal': signal,
        'conclusion': conclusion,
        'reason': reason,
        'action': action,
        'debug_log': debug_log
    }


def run_batch_diagnosis(target_date=None, task_id=None):
    """批量诊断指定日期的所有作品，可选task_id过滤单个任务"""
    if target_date is None:
        target_date = date.today()
    if isinstance(target_date, str):
        date_str = target_date
    else:
        date_str = target_date.strftime('%Y-%m-%d')

    tasks = _cached_tasks_by_date(date_str)
    if task_id is not None:
        tasks = [t for t in tasks if t['id'] == task_id]
    accounts = _cached_accounts()
    results = []

    for task in tasks:
        acc = next((a for a in accounts if a['id'] == task['account_id']), None)
        platform = acc['platform'] if acc else 'douyin'
        works = _cached_works_by_task(task['id'])

        for work in works:
            raw = work['raw_data']
            diag = diagnose_work(platform, raw)

            # 保存诊断结果
            work_mgr.update_work_diagnosis(
                work['id'], signal=diag['signal'],
                conclusion=diag['conclusion'], reason=diag['reason'], action=diag['action']
            )

            results.append({
                'work_id': work['id'],
                'task_name': task['task_name'],
                'account': acc['account_name'] if acc else '未知',
                'platform': platform,
                'work_title': work['work_title'],
                'publish_time': work.get('publish_time') or '未设置',
                'signal': diag['signal'],
                'conclusion': diag['conclusion'],
                'reason': diag['reason'],
                'action': diag['action'],
                'raw_data': raw,
                'debug_log': diag['debug_log']
            })

    return results


from db_schema import init_database, get_archive_stats, get_backup_list, restore_from_backup, export_to_csv, get_connection
from account_manager import AccountManager, PLATFORMS, get_all_platforms, get_platform_icon, get_all_platforms_with_meta
from task_planner import TaskPlanner, STATUS_LABELS, STATUS_COLORS
from config_manager import ConfigManager
from knowledge_manager import KnowledgeManager
from work_manager import WorkManager, save_video_file, get_video_full_path, delete_video_file
from document_manager import DocumentManager, ALLOWED_EXTENSIONS, MAX_FILE_SIZE
from ai_service import get_ai_service, load_ai_config, save_ai_config, get_env_api_key, set_env_api_key
from topic_manager import TopicManager, TOPIC_STATUS, TOPIC_SOURCE, TOPIC_PRIORITY

# 页面配置 - 现代设计主题
st.set_page_config(
    page_title="ODB 运营决策大脑", 
    page_icon="🧠", 
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        'Get Help': 'https://github.com',
        'Report a bug': None,
        'About': 'ODB 运营决策大脑 v2.0 - 智能运营助手'
    }
)

# 初始化数据库和管理器（使用 st.cache_resource 确保跨 rerun 复用）
init_database()

@st.cache_resource
def get_account_mgr():
    return AccountManager()

@st.cache_resource
def get_task_planner():
    return TaskPlanner()

@st.cache_resource
def get_config_mgr():
    return ConfigManager()

@st.cache_resource
def get_work_mgr():
    return WorkManager()

@st.cache_resource
def get_knowledge_mgr():
    return KnowledgeManager()

@st.cache_resource
def get_doc_mgr():
    return DocumentManager()

@st.cache_resource
def get_topic_mgr():
    return TopicManager()

account_mgr = get_account_mgr()
task_planner = get_task_planner()
config_mgr = get_config_mgr()
work_mgr = get_work_mgr()
knowledge_mgr = get_knowledge_mgr()
doc_mgr = get_doc_mgr()
topic_mgr = get_topic_mgr()

# 弹出弹窗操作后排队的提示（需在页面渲染前执行）
_flush_pending_toasts()

# 缓存常用查询结果（账号/配置类 TTL 3~5 秒，任务统计类 15 秒；数据改动后主动调用 st.cache_data.clear() 立刷）
@st.cache_data(ttl=3)
def _cached_accounts():
    return account_mgr.get_all_accounts()

@st.cache_data(ttl=15)
def _cached_task_stats(date_str):
    return task_planner.get_statistics_by_date(date_str)

@st.cache_data(ttl=15)
def _cached_tasks_by_date(date_str):
    return task_planner.get_tasks_by_date(date_str)

@st.cache_data(ttl=15)
def _cached_tasks_by_date_range(start_date, end_date):
    return task_planner.get_tasks_by_date_range(start_date, end_date)

@st.cache_data(ttl=15)
def _cached_summary_by_date_range(start_date, end_date):
    return task_planner.get_summary_by_date_range(start_date, end_date)

@st.cache_data(ttl=10)
def _cached_works_by_task(task_id):
    return work_mgr.get_works_by_task(task_id)

@st.cache_data(ttl=3)
def _cached_content_types(platform=None):
    return config_mgr.get_content_types(platform)

@st.cache_data(ttl=5)
def _cached_platform_metrics(platform):
    return config_mgr.get_platform_metrics(platform)

@st.cache_data(ttl=5)
def _cached_active_metrics(platform):
    return config_mgr.get_active_metrics(platform)

@st.cache_data(ttl=10)
def _cached_knowledge(platform=None, category=None, is_enabled=None):
    return knowledge_mgr.get_all_knowledge(platform=platform, category=category, is_enabled=is_enabled)


def _build_rag_knowledge_context(platform, query, ai_service):
    """构建诊断知识上下文：语义检索 + AI已学习摘要，检索失败回退关键词前N条"""
    learned = ai_service.get_learned_context() if ai_service.is_configured() else ''
    rag_context = ''
    try:
        from rag_service import get_rag_service
        rag_context = get_rag_service().build_context(query, platform=platform, top_k=3, max_chars=1500)
    except Exception:
        rag_context = ''
    if not rag_context:
        knowledge_items = _cached_knowledge(platform=platform)
        rag_context = "\n".join([f"- {k['title']}: {k['content'][:100]}" for k in knowledge_items[:3]])
    if learned:
        return f"{learned}\n\n{rag_context}" if rag_context else learned
    return rag_context

# 缓存版本号 - 用于局部缓存失效
def _get_cache_version():
    if '_cache_version' not in st.session_state:
        st.session_state['_cache_version'] = 0
    return st.session_state['_cache_version']

def _bump_cache_version():
    if '_cache_version' not in st.session_state:
        st.session_state['_cache_version'] = 0
    st.session_state['_cache_version'] += 1

# 现代化设计系统 - 全面UI优化
st.markdown("""
<style>
    /* ==================== CSS变量系统 ==================== */
    :root {
        /* 主色调 - 紫罗兰渐变主题 */
        --primary: #667eea;
        --primary-dark: #5a67d8;
        --primary-light: #764ba2;
        --primary-gradient: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        
        /* 功能色 */
        --success: #27ae60;
        --success-light: #2ecc71;
        --warning: #f39c12;
        --warning-light: #f1c40f;
        --danger: #e74c3c;
        --danger-light: #ec7063;
        --info: #3498db;
        --info-light: #5dade2;
        
        /* 中性色 */
        --gray-50: #f8f9fa;
        --gray-100: #f1f3f5;
        --gray-200: #e9ecef;
        --gray-300: #dee2e6;
        --gray-400: #ced4da;
        --gray-500: #adb5bd;
        --gray-600: #868e96;
        --gray-700: #495057;
        --gray-800: #343a40;
        --gray-900: #212529;
        
        /* 文字颜色 */
        --text-primary: #2c3e50;
        --text-secondary: #6c757d;
        --text-muted: #95a5a6;
        --text-white: #ffffff;
        
        /* 背景色 */
        --bg-primary: #ffffff;
        --bg-secondary: #f8f9fa;
        --bg-tertiary: #e9ecef;
        
        /* 边框和阴影 */
        --border-radius-sm: 6px;
        --border-radius-md: 10px;
        --border-radius-lg: 16px;
        --border-radius-xl: 24px;
        --shadow-sm: 0 1px 3px rgba(0,0,0,0.08);
        --shadow-md: 0 4px 12px rgba(0,0,0,0.1);
        --shadow-lg: 0 8px 24px rgba(0,0,0,0.12);
        --shadow-xl: 0 16px 48px rgba(0,0,0,0.16);
        
        /* 间距 */
        --spacing-xs: 0.25rem;
        --spacing-sm: 0.5rem;
        --spacing-md: 1rem;
        --spacing-lg: 1.5rem;
        --spacing-xl: 2rem;
        
        /* 字体 */
        --font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
        --font-size-xs: 0.75rem;
        --font-size-sm: 0.875rem;
        --font-size-md: 1rem;
        --font-size-lg: 1.125rem;
        --font-size-xl: 1.5rem;
        --font-size-2xl: 2rem;
        
        /* 过渡 */
        --transition-fast: 0.15s ease;
        --transition-normal: 0.25s ease;
        --transition-slow: 0.4s cubic-bezier(0.4, 0, 0.2, 1);
    }

    /* ==================== 全局基础样式 ==================== */
    .stApp {
        font-family: var(--font-family);
        color: var(--text-primary);
        line-height: 1.6;
    }
    
    .block-container {
        padding-top: 0.5rem;
        padding-bottom: 2rem;
        max-width: 1400px;
    }

    /* 页面主标题 - 紧凑样式 */
    .main-header {
        font-size: 1.4rem !important;
        font-weight: 700 !important;
        margin: 0 0 4px 0 !important;
        padding: 0 !important;
        color: #2d3561 !important;
        line-height: 1.2 !important;
    }

    /* ==================== 侧边栏优化 ==================== */
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1a1c2e 0%, #2d3561 100%);
        border-right: none;
        box-shadow: var(--shadow-lg);
    }
    
    [data-testid="stSidebar"] .block-container {
        padding-top: 2rem;
        color: #e8eaf6;
    }
    
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3 {
        color: #ffffff !important;
    }
    
    [data-testid="stSidebar"] p,
    [data-testid="stSidebar"] label {
        color: #b8bdd9 !important;
    }
    
    /* 侧边栏导航项 */
    [data-testid="stSidebar"] .stRadio > div {
        background: rgba(255,255,255,0.05);
        border-radius: var(--border-radius-md);
        padding: 0.5rem;
        gap: 0.25rem;
    }
    
    [data-testid="stSidebar"] .stRadio label {
        color: #e8eaf6 !important;
        padding: 0.5rem 0.75rem;
        border-radius: var(--border-radius-sm);
        transition: var(--transition-fast);
        cursor: pointer;
    }
    
    [data-testid="stSidebar"] .stRadio label:hover {
        background: rgba(255,255,255,0.1);
        transform: translateX(4px);
    }
    
    [data-testid="stSidebar"] .stRadio [aria-checked="true"] label {
        background: var(--primary-gradient);
        color: white !important;
        font-weight: 600;
        box-shadow: var(--shadow-md);
    }
    
    /* 侧边栏日期显示 */
    [data-testid="stSidebar"] .stMarkdown {
        color: #b8bdd9;
    }
    
    /* 折叠按钮 */
    [data-testid="collapsedControl"] button {
        background: rgba(255,255,255,0.1) !important;
        border-radius: 50% !important;
        transition: var(--transition-fast);
    }
    
    [data-testid="collapsedControl"] button:hover {
        background: rgba(255,255,255,0.2) !important;
        transform: scale(1.1);
    }

    /* ==================== 主内容区优化 ==================== */
    main .block-container {
        padding-top: 0.5rem;
    }

    /* 消除元素之间的默认间距 */
    main .stElementContainer {
        margin-top: 0 !important;
        margin-bottom: 0 !important;
    }

    main .stMarkdown {
        margin-top: 0 !important;
        margin-bottom: 0 !important;
    }
    
    /* 标题样式 */
    h1, h2, h3 {
        font-weight: 700;
        letter-spacing: -0.02em;
        color: var(--text-primary);
        margin: 0 !important;
        padding: 0 !important;
    }

    h1 { margin: 0 0 4px 0 !important; }
    h2 { margin: 0 0 8px 0 !important; }
    h3 { margin: 12px 0 4px 0 !important; }
    
    h1:not(.main-header) {
        font-size: var(--font-size-2xl);
        background: var(--primary-gradient);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
    
    h2 {
        font-size: var(--font-size-xl);
        border-bottom: 2px solid var(--gray-200);
        padding-bottom: 0.5rem;
        margin-bottom: 0.5rem !important;
    }
    
    h3 {
        font-size: var(--font-size-lg);
    }

    /* ==================== 统计卡片优化 ==================== */
    .stat-card {
        background: var(--primary-gradient);
        color: white;
        padding: var(--spacing-md) var(--spacing-lg);
        border-radius: var(--border-radius-lg);
        text-align: center;
        box-shadow: var(--shadow-md);
        min-height: 90px;
        display: flex;
        flex-direction: column;
        justify-content: center;
        transition: var(--transition-normal);
        position: relative;
        overflow: hidden;
    }
    
    .stat-card::before {
        content: '';
        position: absolute;
        top: 0;
        left: -100%;
        width: 100%;
        height: 100%;
        background: linear-gradient(90deg, transparent, rgba(255,255,255,0.2), transparent);
        transition: left 0.5s ease;
    }
    
    .stat-card:hover::before {
        left: 100%;
    }
    
    .stat-card:hover {
        transform: translateY(-4px);
        box-shadow: var(--shadow-lg);
    }
    
    .stat-card h3 { 
        color: rgba(255,255,255,0.9); 
        margin: 0; 
        font-size: var(--font-size-sm); 
        font-weight: 500;
        letter-spacing: 0.02em;
    }
    
    .stat-card h2 { 
        color: white; 
        margin: 0.5rem 0 0; 
        font-size: var(--font-size-2xl); 
        font-weight: 700;
        text-shadow: 0 2px 4px rgba(0,0,0,0.1);
    }
    
    .stat-card-green { background: linear-gradient(135deg, #11998e 0%, #38ef7d 100%); }
    .stat-card-orange { background: linear-gradient(135deg, #f093fb 0%, #f5576c 100%); }
    .stat-card-blue { background: linear-gradient(135deg, #4facfe 0%, #00f2fe 100%); }
    .stat-card-purple { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); }
    .stat-card-gray { background: linear-gradient(135deg, #606c88 0%, #3f4c6b 100%); }
    .stat-card-pink { background: linear-gradient(135deg, #ff9a9e 0%, #fad0c4 100%); }
    .stat-card-red { background: linear-gradient(135deg, #eb3349 0%, #f45c43 100%); }
    .stat-card-teal { background: linear-gradient(135deg, #00b09b 0%, #96c93d 100%); }

    /* ==================== 任务卡片优化 ==================== */
    .task-card {
        background: var(--bg-primary);
        border-radius: var(--border-radius-lg);
        padding: var(--spacing-lg);
        margin: var(--spacing-sm) 0;
        border-left: 4px solid var(--primary);
        box-shadow: var(--shadow-sm);
        transition: var(--transition-normal);
        position: relative;
    }
    
    .task-card:hover {
        box-shadow: var(--shadow-xl);
        transform: translateY(-2px);
        border-left-width: 6px;
    }
    
    .task-header { 
        display: flex; 
        justify-content: space-between; 
        align-items: center; 
        flex-wrap: wrap; 
        gap: var(--spacing-md); 
    }
    
    .task-title { 
        font-size: var(--font-size-lg); 
        font-weight: 700; 
        color: var(--text-primary); 
        margin: 0;
        background: none;
        -webkit-text-fill-color: initial;
    }
    
    .task-meta { 
        font-size: var(--font-size-sm); 
        color: var(--text-secondary); 
        margin-top: var(--spacing-sm); 
    }
    
    .task-meta span { 
        margin-right: var(--spacing-md);
        display: inline-flex;
        align-items: center;
        gap: 0.25rem;
    }

    /* ==================== 徽章优化 ==================== */
    .badge { 
        display: inline-flex;
        align-items: center;
        padding: 0.35rem 0.75rem; 
        border-radius: 20px; 
        font-size: var(--font-size-xs); 
        font-weight: 600;
        transition: var(--transition-fast);
    }
    
    .badge:hover {
        transform: scale(1.05);
    }
    
    .badge-type { 
        background: linear-gradient(135deg, #e8f4f8 0%, #d4edda 100%); 
        color: #0277bd; 
    }
    
    .badge-status-done { 
        background: linear-gradient(135deg, #d4edda 0%, #c3e6cb 100%); 
        color: #155724; 
    }
    
    .badge-status-empty { 
        background: linear-gradient(135deg, #f8d7da 0%, #f5c6cb 100%); 
        color: #721c24; 
    }
    
    .status-badge { 
        display: inline-flex;
        align-items: center;
        padding: 0.15rem 0.6rem; 
        border-radius: 20px; 
        font-size: 0.72rem; 
        font-weight: 700; 
        color: white;
        box-shadow: var(--shadow-sm);
    }

    /* ==================== 优先级标签 ==================== */
    .priority-high { 
        background: linear-gradient(135deg, #e74c3c 0%, #c0392b 100%); 
        color: white; 
        padding: 0.25rem 0.6rem; 
        border-radius: var(--border-radius-sm); 
        font-size: var(--font-size-xs); 
        font-weight: 700;
        box-shadow: 0 2px 4px rgba(231, 76, 60, 0.3);
    }
    
    .priority-medium { 
        background: linear-gradient(135deg, #f39c12 0%, #d68910 100%); 
        color: white; 
        padding: 0.25rem 0.6rem; 
        border-radius: var(--border-radius-sm); 
        font-size: var(--font-size-xs); 
        font-weight: 700;
        box-shadow: 0 2px 4px rgba(243, 156, 18, 0.3);
    }
    
    .priority-low { 
        background: linear-gradient(135deg, #27ae60 0%, #1e8449 100%); 
        color: white; 
        padding: 0.25rem 0.6rem; 
        border-radius: var(--border-radius-sm); 
        font-size: var(--font-size-xs); 
        font-weight: 700;
        box-shadow: 0 2px 4px rgba(39, 174, 96, 0.3);
    }

    /* ==================== 作品条目优化 ==================== */
    .work-item {
        background: var(--bg-primary);
        border-radius: var(--border-radius-md);
        padding: var(--spacing-md);
        margin: var(--spacing-sm) 0;
        border: 1px solid var(--gray-200);
        display: flex;
        gap: var(--spacing-md);
        align-items: center;
        flex-wrap: wrap;
        transition: var(--transition-normal);
    }
    
    .work-item:hover {
        box-shadow: var(--shadow-md);
        border-color: var(--primary);
        transform: translateX(4px);
    }
    
    .work-thumb {
        width: 64px; 
        height: 64px; 
        border-radius: var(--border-radius-md);
        background: var(--primary-gradient);
        display: flex; 
        align-items: center; 
        justify-content: center;
        color: white; 
        font-size: 1.75rem; 
        flex-shrink: 0;
        box-shadow: var(--shadow-sm);
        transition: var(--transition-normal);
    }
    
    .work-thumb:hover {
        transform: scale(1.05) rotate(5deg);
    }
    
    .work-thumb.img {
        background-size: cover; 
        background-position: center;
    }
    
    .work-info { 
        flex: 1; 
        min-width: 200px; 
    }
    
    .work-title { 
        font-weight: 600; 
        color: var(--text-primary); 
        font-size: var(--font-size-md); 
        margin: 0;
    }
    
    .work-details { 
        font-size: var(--font-size-xs); 
        color: var(--text-secondary); 
        margin-top: 0.25rem;
        display: flex;
        flex-wrap: wrap;
        gap: 0.5rem;
    }
    
    .work-actions { 
        display: flex; 
        gap: var(--spacing-sm); 
        flex-shrink: 0; 
    }

    /* ==================== 进度条优化 ==================== */
    .progress-bar { 
        height: 12px; 
        background: var(--gray-200); 
        border-radius: 6px; 
        overflow: hidden;
        box-shadow: inset 0 1px 3px rgba(0,0,0,0.1);
    }
    
    .progress-fill { 
        height: 100%; 
        border-radius: 6px; 
        transition: width 0.5s cubic-bezier(0.4, 0, 0.2, 1);
        position: relative;
    }
    
    .progress-fill::after {
        content: '';
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        bottom: 0;
        background: linear-gradient(90deg, transparent, rgba(255,255,255,0.3), transparent);
        animation: shimmer 2s infinite;
    }
    
    @keyframes shimmer {
        0% { transform: translateX(-100%); }
        100% { transform: translateX(100%); }
    }

    /* ==================== 截止时间指示器 ==================== */
    .dl-overdue { color: var(--danger); font-weight: 700; }
    .dl-near { color: var(--warning); font-weight: 600; }
    .dl-normal { color: var(--success); }
    .dl-no-set { color: var(--gray-500); }
    
    .deadline-tag {
        display: inline-flex;
        align-items: center;
        padding: 0.15rem 0.45rem;
        border-radius: var(--border-radius-sm);
        font-size: 0.72rem;
        font-weight: 600;
        margin: 0;
    }
    
    .deadline-tag.overdue { 
        background: linear-gradient(135deg, #fdecea 0%, #fadbd8 100%); 
        color: #c0392b;
        animation: pulse-red 2s infinite;
    }
    
    .deadline-tag.near { 
        background: linear-gradient(135deg, #fef5e7 0%, #fdebd0 100%); 
        color: #d68910; 
    }
    
    .deadline-tag.normal { 
        background: linear-gradient(135deg, #e8f8f5 0%, #d5f5e3 100%); 
        color: #1e8449; 
    }
    
    .deadline-tag.none { 
        background: linear-gradient(135deg, #eaecee 0%, #d5d8dc 100%); 
        color: #7b7d7d; 
    }
    
    @keyframes pulse-red {
        0%, 100% { opacity: 1; }
        50% { opacity: 0.7; }
    }

    .reminder-tag {
        display: inline-flex;
        align-items: center;
        padding: 0.15rem 0.5rem;
        border-radius: var(--border-radius-sm);
        font-size: var(--font-size-xs);
        background: linear-gradient(135deg, #eaf2f8 0%, #d6eaf8 100%);
        color: #2874a6;
        margin-left: var(--spacing-xs);
    }

    /* ==================== 筛选徽章优化 ==================== */
    .filter-badge {
        background: var(--primary-gradient) !important;
        color: white !important;
        border-radius: var(--border-radius-md) !important;
        padding: var(--spacing-sm) var(--spacing-md) !important;
        box-shadow: var(--shadow-md) !important;
        font-weight: 600 !important;
    }

    /* ==================== 确认对话框优化 ==================== */
    .confirm-dialog {
        border-radius: var(--border-radius-lg) !important;
        box-shadow: var(--shadow-xl) !important;
        animation: slideDown 0.3s ease-out;
    }
    
    @keyframes slideDown {
        from {
            opacity: 0;
            transform: translateY(-20px);
        }
        to {
            opacity: 1;
            transform: translateY(0);
        }
    }

    /* ==================== 按钮样式优化 ==================== */
    .stButton > button {
        border-radius: var(--border-radius-md) !important;
        font-weight: 600 !important;
        transition: var(--transition-normal) !important;
        border: none !important;
        box-shadow: var(--shadow-sm) !important;
    }
    
    .stButton > button:hover {
        transform: translateY(-2px) !important;
        box-shadow: var(--shadow-md) !important;
    }
    
    .stButton > button:active {
        transform: translateY(0) !important;
    }
    
    .stButton > button[kind="primary"] {
        background: var(--primary-gradient) !important;
        color: white !important;
    }
    
    .stButton > button[kind="primary"]:hover {
        box-shadow: 0 4px 16px rgba(102, 126, 234, 0.4) !important;
    }

    /* ==================== 输入框优化 ==================== */
    .stTextInput > div > div > input,
    .stDateInput input,
    .stSelectbox select {
        border-radius: var(--border-radius-md) !important;
        border: 2px solid var(--gray-200) !important;
        transition: var(--transition-fast) !important;
    }
    
    .stTextInput > div > div > input:focus,
    .stDateInput input:focus,
    .stSelectbox select:focus {
        border-color: var(--primary) !important;
        box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.15) !important;
    }

    /* ==================== 响应式布局 ==================== */
    .action-row {
        display: flex;
        flex-wrap: nowrap;
        gap: var(--spacing-md);
        width: 100%;
        align-items: stretch;
    }
    
    .action-row > div {
        flex: 1 1 0;
        min-width: 0;
    }
    
    .action-row > div > div {
        width: 100%;
    }
    
    .work-action-row {
        display: flex;
        flex-wrap: nowrap;
        gap: var(--spacing-sm);
        width: 100%;
    }
    
    .work-action-row > div {
        flex: 1 1 0;
        min-width: 0;
    }
    
    .confirm-btn-row {
        display: flex;
        flex-wrap: nowrap;
        gap: var(--spacing-sm);
        width: 100%;
    }
    
    .confirm-btn-row > div:first-child {
        flex: 0 1 auto;
    }
    
    .confirm-btn-row > div:nth-child(2) {
        flex: 0 1 auto;
    }
    
    .confirm-btn-row > div:last-child {
        flex: 1 1 auto;
    }
    
    .filter-row {
        display: flex;
        flex-wrap: nowrap;
        gap: var(--spacing-sm);
        width: 100%;
    }

    /* ==================== 任务作品头部 ==================== */
    .task-works-header { 
        display: flex; 
        justify-content: space-between; 
        align-items: center; 
        margin: var(--spacing-md) 0 var(--spacing-sm); 
        padding: 0 var(--spacing-sm);
    }
    
    .task-works-header h4 { 
        margin: 0; 
        font-size: var(--font-size-md); 
        color: var(--gray-700);
        font-weight: 600;
    }
    
    .works-filter-bar { 
        display: flex; 
        gap: var(--spacing-md); 
        flex-wrap: wrap; 
        align-items: center; 
        margin-bottom: var(--spacing-md);
    }
    
    .works-filter-bar label { 
        font-size: var(--font-size-sm); 
        color: var(--text-secondary); 
    }

    /* ==================== 滚动条美化 ==================== */
    ::-webkit-scrollbar {
        width: 8px;
        height: 8px;
    }
    
    ::-webkit-scrollbar-track {
        background: var(--gray-100);
        border-radius: 4px;
    }
    
    ::-webkit-scrollbar-thumb {
        background: var(--gray-400);
        border-radius: 4px;
        transition: var(--transition-fast);
    }
    
    ::-webkit-scrollbar-thumb:hover {
        background: var(--gray-500);
    }

    /* ==================== 响应式断点 ==================== */
    @media (max-width: 1024px) {
        .block-container {
            padding: 1rem;
        }
    }
    
    @media (max-width: 768px) {
        .task-header { 
            flex-direction: column; 
            align-items: flex-start; 
        }
        
        .work-item { 
            flex-direction: column; 
            align-items: flex-start; 
        }
        
        .work-actions { 
            width: 100%; 
            justify-content: flex-end; 
        }
        
        .action-row {
            flex-wrap: wrap;
            gap: var(--spacing-sm);
        }
        
        .action-row > div {
            flex: 1 1 calc(50% - 0.25rem);
            min-width: calc(50% - 0.25rem);
        }
        
        .work-action-row {
            flex-wrap: wrap;
        }
        
        .filter-row {
            flex-wrap: wrap;
        }
        
        .stat-card {
            min-height: 80px;
            padding: var(--spacing-sm) var(--spacing-md);
        }
        
        .stat-card h2 {
            font-size: var(--font-size-xl);
        }
        
        .work-details {
            flex-direction: column;
            gap: 0.25rem;
        }
    }
    
    @media (max-width: 480px) {
        .action-row > div {
            flex: 1 1 100%;
        }
        
        h1 {
            font-size: 1.5rem;
        }
        
        .block-container {
            padding: 0.5rem;
        }
        
        .work-thumb {
            width: 48px;
            height: 48px;
            font-size: 1.25rem;
        }
    }

    /* ==================== 动画关键帧 ==================== */
    @keyframes fadeIn {
        from { opacity: 0; }
        to { opacity: 1; }
    }
    
    @keyframes scaleIn {
        from {
            opacity: 0;
            transform: scale(0.95);
        }
        to {
            opacity: 1;
            transform: scale(1);
        }
    }
    
    @keyframes slideInLeft {
        from {
            opacity: 0;
            transform: translateX(-20px);
        }
        to {
            opacity: 1;
            transform: translateX(0);
        }
    }
    
    /* ==================== Streamlit组件覆盖 ==================== */
    div[data-testid="stMetric"] { 
        padding: 0 !important; 
    }
    
    .stAlert {
        border-radius: var(--border-radius-md) !important;
        border: none !important;
        box-shadow: var(--shadow-sm) !important;
    }
    
    .stExpander {
        border-radius: var(--border-radius-md) !important;
        border: 1px solid var(--gray-200) !important;
        overflow: hidden;
    }
    
    .stExpander summary {
        padding: var(--spacing-sm) var(--spacing-md) !important;
        font-weight: 600 !important;
        background: var(--gray-50);
        transition: var(--transition-fast);
    }
    
    .stExpander summary:hover {
        background: var(--gray-100);
    }
    
    .stTable {
        border-radius: var(--border-radius-md) !important;
        overflow: hidden;
        box-shadow: var(--shadow-sm);
    }
    
    /* 加载动画 */
    .stSpinner > div {
        border-color: var(--primary) transparent transparent transparent !important;
    }

    /* ==================== 暗色模式支持 ==================== */
    @media (prefers-color-scheme: dark) {
        :root {
            --bg-primary: #1a1c2e;
            --bg-secondary: #2d3561;
            --text-primary: #e8eaf6;
            --text-secondary: #b8bdd9;
            --gray-100: #2d3561;
            --gray-200: #3d4571;
        }
        
        .work-item {
            background: var(--bg-primary);
            border-color: var(--gray-200);
        }
        
        .work-title {
            color: var(--text-primary);
        }
        
        .work-details {
            color: var(--text-secondary);
        }
        
        .badge-type {
            background: rgba(102, 126, 234, 0.2);
            color: #a5b4fc;
        }
        
        .stExpander summary {
            background: var(--bg-secondary);
            color: var(--text-primary);
        }
    }

    /* ==================== 筛选卡片容器 ==================== */
    .filter-card {
        background: linear-gradient(135deg, #f8f9ff 0%, #f0f2ff 100%);
        border-radius: 14px;
        border: 1px solid rgba(102, 126, 234, 0.15);
        padding: 12px 16px;
        margin: 0 0 12px 0;
        box-shadow: 0 2px 8px rgba(102, 126, 234, 0.06);
    }
    
    .filter-card-header {
        display: flex;
        align-items: center;
        gap: 8px;
        margin: 0 0 10px 0;
        padding: 0 0 6px 0;
        border-bottom: 1px solid rgba(102, 126, 234, 0.1);
        font-weight: 700;
        font-size: 0.9rem;
        color: #3a3f5c;
    }
    
    .filter-card-submit {
        display: flex;
        align-items: center;
        gap: 10px;
        margin-top: 12px;
        padding-top: 10px;
        border-top: 1px solid rgba(102, 126, 234, 0.1);
    }

    /* ==================== 快捷日期按钮 ==================== */
    .quick-date-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 4px;
        padding: 6px 12px;
        border-radius: 20px;
        background: linear-gradient(135deg, #eef1ff 0%, #e4e8ff 100%);
        border: 1px solid rgba(102, 126, 234, 0.2);
        color: #5a67d8;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.2s ease;
        white-space: nowrap;
    }
    .quick-date-btn:hover {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        transform: translateY(-1px);
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3);
    }

    /* ==================== 当前筛选徽章 ==================== */
    .current-filter-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 16px;
        background: linear-gradient(135deg, #667eea 0%, #5a67d8 100%);
        color: white;
        border-radius: 10px;
        font-size: 0.85rem;
        font-weight: 600;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.25);
    }

    /* ==================== 增强版任务卡片进度条 ==================== */
    .task-progress-track {
        height: 10px;
        background: linear-gradient(90deg, #e8ebf2 0%, #eef1f8 100%);
        border-radius: 5px;
        overflow: hidden;
        box-shadow: inset 0 1px 3px rgba(0,0,0,0.06);
        position: relative;
    }
    
    .task-progress-fill {
        height: 100%;
        border-radius: 5px;
        transition: width 0.5s cubic-bezier(0.4, 0, 0.2, 1);
        position: relative;
    }
    
    .task-progress-fill::after {
        content: '';
        position: absolute;
        top: 0; left: 0; right: 0; bottom: 0;
        background: linear-gradient(90deg, transparent 0%, rgba(255,255,255,0.4) 50%, transparent 100%);
        animation: shimmer 2s infinite;
    }
    
    .progress-gradient-normal {
        background: linear-gradient(90deg, #667eea 0%, #764ba2 100%);
        box-shadow: 0 2px 6px rgba(102, 126, 234, 0.4);
    }
    
    .progress-gradient-warning {
        background: linear-gradient(90deg, #f39c12 0%, #f1c40f 100%);
        box-shadow: 0 2px 6px rgba(243, 156, 18, 0.4);
    }
    
    .progress-gradient-danger {
        background: linear-gradient(90deg, #e74c3c 0%, #ec7063 100%);
        box-shadow: 0 2px 6px rgba(231, 76, 60, 0.4);
    }
    
    .progress-gradient-success {
        background: linear-gradient(90deg, #27ae60 0%, #2ecc71 100%);
        box-shadow: 0 2px 6px rgba(39, 174, 96, 0.4);
    }
    
    .progress-gradient-info {
        background: linear-gradient(90deg, #3498db 0%, #5dade2 100%);
        box-shadow: 0 2px 6px rgba(52, 152, 219, 0.4);
    }

    /* ==================== 增强版任务卡片容器 ==================== */
    .enhanced-task-card {
        background: linear-gradient(135deg, #ffffff 0%, #fafbff 100%);
        border-radius: 12px;
        padding: 14px 18px;
        margin: 10px 0;
        border: 1px solid rgba(102, 126, 234, 0.12);
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.04);
        transition: all 0.2s ease;
    }
    
    .enhanced-task-card:hover {
        box-shadow: 0 6px 20px rgba(102, 126, 234, 0.12);
        transform: translateY(-1px);
        border-color: rgba(102, 126, 234, 0.25);
    }

    /* ==================== 标签增强 ==================== */
    .enhanced-deadline-tag {
        display: inline-flex;
        align-items: center;
        padding: 3px 8px;
        border-radius: 12px;
        font-size: 0.75rem;
        font-weight: 600;
        white-space: nowrap;
    }
    
    .enhanced-deadline-tag.overdue {
        background: linear-gradient(135deg, #ffecec 0%, #ffd6d6 100%);
        color: #d63031;
    }
    
    .enhanced-deadline-tag.near {
        background: linear-gradient(135deg, #fff4e0 0%, #ffe8b0 100%);
        color: #e67e22;
    }
    
    .enhanced-deadline-tag.normal {
        background: linear-gradient(135deg, #e8f8ef 0%, #c8f0d8 100%);
        color: #27ae60;
    }
    
    .enhanced-deadline-tag.none {
        background: linear-gradient(135deg, #eef1f8 0%, #dde3f0 100%);
        color: #5a67d8;
    }

    .enhanced-status-badge {
        display: inline-flex;
        align-items: center;
        padding: 3px 10px;
        border-radius: 12px;
        font-size: 0.75rem;
        font-weight: 700;
        color: white;
        box-shadow: 0 2px 6px rgba(0,0,0,0.12);
    }

    /* ==================== 统一弹窗交互样式（模态 + 动画过渡） ==================== */
    @keyframes odbModalIn {
        from { opacity: 0; transform: translateY(-20px) scale(0.96); }
        to   { opacity: 1; transform: translateY(0) scale(1); }
    }
    @keyframes odbModalOut {
        from { opacity: 1; transform: translateY(0) scale(1); }
        to   { opacity: 0; transform: translateY(-12px) scale(0.97); }
    }
    @keyframes odbOverlayIn {
        from { opacity: 0; }
        to   { opacity: 1; }
    }
    /* 遮罩淡入 */
    [data-testid="stDialog"] > div,
    [data-testid="stDialog"] div[data-testid="stVerticalBlock"]:has(> div [data-testid="stVerticalBlockBorderWrapper"]) {
        animation: odbOverlayIn 0.18s ease-out;
    }
    /* 弹窗主体：弹性缩放进入 */
    [data-testid="stDialog"] [data-testid="stVerticalBlockBorderWrapper"],
    [data-testid="stDialog"] [role="dialog"],
    [data-testid="stDialog"] dialog {
        animation: odbModalIn 0.28s cubic-bezier(0.34, 1.4, 0.64, 1);
        border-radius: 14px !important;
        box-shadow: 0 18px 50px rgba(60, 60, 120, 0.28) !important;
    }
    /* 弹窗标题栏 */
    [data-testid="stDialog"] h3, [data-testid="stDialog"] h2 {
        font-weight: 700 !important;
        letter-spacing: 0.3px;
    }
    /* 弹窗内消息提示样式 */
    .odb-modal-info, .odb-modal-danger {
        border-radius: 10px;
        padding: 0.85rem 1.1rem;
        margin: 0.2rem 0 0.9rem 0;
        line-height: 1.6;
        color: #333;
        font-size: 0.95rem;
        white-space: pre-wrap;
        animation: odbModalIn 0.3s ease;
    }
    .odb-modal-info { border: 1.5px solid #90caf9; background: linear-gradient(135deg, #eaf4ff 0%, #f3f9ff 100%); }
    .odb-modal-danger { border: 1.5px solid #ef9a9a; background: linear-gradient(135deg, #fdf1f1 0%, #fff7f7 100%); }
    /* 弹窗内主按钮微交互 */
    [data-testid="stDialog"] button[kind="primary"] {
        transition: transform 0.12s ease, box-shadow 0.12s ease;
    }
    [data-testid="stDialog"] button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.4);
    }
</style>
""", unsafe_allow_html=True)


# ==================== 页面：账号管理 ====================

def _do_migrate_account(account_id, target, account_name, old_platform):
    """执行账号平台迁移（弹窗回调）"""
    ok = account_mgr.update_account_platform(account_id, target)
    if ok:
        queue_toast(f"已将「{account_name}」的 platform 从 `{old_platform}` 迁移到 `{target}`")
        st.cache_data.clear()
    else:
        queue_toast("迁移失败，请重试", icon="❌")


def _do_batch_migrate(ids, new_plat, old_plat):
    """批量迁移账号平台（弹窗回调）"""
    n = account_mgr.batch_update_platform(ids, new_plat)
    queue_toast(f"已批量迁移 {n} 个账号（platform: `{old_plat}` → `{new_plat}`）")
    st.cache_data.clear()


def render_account_page():
    st.markdown('<h1 class="main-header">👥 账号管理</h1>', unsafe_allow_html=True)
    st.markdown("---")

    all_platforms = get_all_platforms()
    all_platforms_meta = get_all_platforms_with_meta()

    # ========== 平台迁移诊断横幅 ==========
    mismatch_accounts = account_mgr.get_platform_mismatch_accounts()
    if mismatch_accounts:
        st.markdown(
            '<div style="background:#78350f;border:1px solid #f59e0b;border-radius:8px;'
            'padding:14px 18px;margin-bottom:16px;color:#fef3c7;">'
            '⚠️ <b>检测到账号的平台字段与自定义平台不匹配！</b></div>',
            unsafe_allow_html=True
        )
        with st.expander(f"🔧 平台迁移工具（共 {len(mismatch_accounts)} 个账号需要处理）", expanded=True):
            st.caption(
                "以下账号的 platform 字段值不在任何已注册的平台列表中。"
                "这通常是因为创建账号时使用了旧的平台选项（如「其他」），"
                "后来才添加了对应的自定义平台。请将它们迁移到正确的平台 key。"
            )
            for acc in mismatch_accounts:
                col_a, col_b, col_c = st.columns([3, 2, 1])
                with col_a:
                    st.markdown(f"👤 **{acc['account_name']}**  "
                                f"<span style='color:#fbbf24;font-size:0.85em;'>当前 platform: `{acc['platform']}`</span>",
                                unsafe_allow_html=True)
                with col_b:
                    target = st.selectbox(
                        "迁移到",
                        list(all_platforms.keys()),
                        format_func=lambda x: f"{all_platforms[x]} ({x})",
                        key=f"migrate_target_{acc['id']}"
                    )
                with col_c:
                    if st.button("迁移", key=f"migrate_{acc['id']}", use_container_width=True):
                        modal_confirm(
                            f"migrate_{acc['id']}", "迁移账号平台",
                            f"确定将账号「{acc['account_name']}」的 platform 从 `{acc['platform']}` 迁移到 `{target}` 吗？",
                            confirm_label="迁移",
                            on_confirm=lambda aid=acc['id'], t=target, an=acc['account_name'], op=acc['platform']:
                                _do_migrate_account(aid, t, an, op)
                        )
            st.markdown("---")
            st.markdown("**批量迁移**（相同旧 platform → 新 platform）：")
            unique_old = list({a['platform'] for a in mismatch_accounts})
            b1, b2, b3 = st.columns(3)
            with b1:
                old_plat = st.selectbox("旧 platform 值", unique_old, key="batch_old_plat")
            with b2:
                new_plat = st.selectbox("迁移到新 platform", list(all_platforms.keys()),
                                        format_func=lambda x: f"{all_platforms[x]} ({x})",
                                        key="batch_new_plat")
            with b3:
                batch_btn = st.button("⚡ 执行批量迁移", use_container_width=True)
            if batch_btn:
                ids = [a['id'] for a in mismatch_accounts if a['platform'] == old_plat]
                if not ids:
                    st.warning(f"没有找到 platform 为 `{old_plat}` 的待迁移账号")
                else:
                    modal_confirm(
                        "batch_migrate_conf", "批量迁移账号平台",
                        f"确定将 {len(ids)} 个 platform 为 `{old_plat}` 的账号批量迁移到 `{new_plat}` 吗？",
                        confirm_label="批量迁移",
                        on_confirm=lambda ids=ids, np=new_plat, op=old_plat: _do_batch_migrate(ids, np, op)
                    )
        st.markdown("---")

    # 统计卡片：动态生成（flex 布局，一行等间距）
    stats = account_mgr.get_account_statistics()
    card_colors = ['stat-card-purple', 'stat-card-blue', 'stat-card-green', 'stat-card-orange', 'stat-card-pink', 'stat-card-teal']
    stat_cards_html = f'<div class="stat-card {card_colors[0]}" style="flex:1;"><h3>📝 总账号</h3><h2>{stats["total"]}</h2></div>'
    for i, plat in enumerate(all_platforms_meta):
        count = stats["platform_stats"].get(plat['key'], 0)
        icon = plat['icon']
        name = plat['name']
        color = card_colors[(i + 1) % len(card_colors)]
        stat_cards_html += f'<div class="stat-card {color}" style="flex:1;"><h3>{icon} {name}</h3><h2>{count}</h2></div>'
    st.html(f'<div style="display:flex;gap:16px;margin-bottom:16px;">{stat_cards_html}</div>')

    st.markdown("---")

    # 自定义平台管理（弹窗模式）
    with st.expander("⚙️ 平台管理（添加自定义平台）", expanded=False):
        st.markdown('<div class="filter-card">', unsafe_allow_html=True)
        if st.button("➕ 新增自定义平台", key="open_new_platform_modal", type="primary", use_container_width=False):
            new_platform_modal()

        # 自定义平台列表
        custom_list = account_mgr.get_custom_platforms_list()
        if custom_list:
            st.markdown("**📋 自定义平台列表**")
            for cp in custom_list:
                icon = cp['icon'] or '🎯'
                pkey = cp['platform_key']
                pname = cp['platform_name']
                # 检查当前平台的内容类型数量
                _cp_cts = config_mgr.get_content_types(pkey)
                col_a, col_b, col_c, col_d = st.columns([3, 1.5, 0.8, 0.8])
                with col_a:
                    ct_status = f"✅ {len(_cp_cts)} 个内容类型" if _cp_cts else "⚠️ 尚未配置内容类型"
                    st.markdown(f"{icon} **{pname}** (`{pkey}`) — <span style='color:#94a3b8;font-size:0.85em'>{ct_status}</span>",
                                unsafe_allow_html=True)
                with col_b:
                    if not _cp_cts:
                        tpl_choice = st.selectbox(
                            "填充模板",
                            ["通用短视频", "通用图文"],
                            key=f"tpl_fill_{cp['id']}",
                            label_visibility="collapsed"
                        )
                with col_c:
                    if not _cp_cts:
                        if st.button("⚡ 一键填充", key=f"fill_ct_{cp['id']}", use_container_width=True):
                            _tpl_choice = tpl_choice
                            modal_confirm(
                                f"fill_ct_conf_{cp['id']}", f"一键填充内容类型",
                                f"确定为「{pname}」填充一套「{_tpl_choice}」通用内容类型？",
                                confirm_label="填充",
                                on_confirm=lambda pk=pkey, pn=pname, tc=_tpl_choice: _do_fill_platform_ct(pk, pn, tc)
                            )
                    else:
                        # 已经有内容类型的平台：提供快速重置入口
                        if st.button("↺ 重置为通用", key=f"reset_ct_{cp['id']}", use_container_width=True):
                            modal_confirm(
                                f"reset_ct_conf_{cp['id']}", f"重置「{pname}」内容类型",
                                f"确定为「{pname}」新增一套通用短视频内容类型？\n（现有 {len(_cp_cts)} 个内容类型不会被删除）",
                                confirm_label="确认新增",
                                on_confirm=lambda pk=pkey, pn=pname: _do_fill_platform_ct(pk, pn, "通用短视频")
                            )
                with col_d:
                    if st.button("🗑️ 删除", key=f"del_cp_{cp['id']}", use_container_width=True):
                        modal_confirm(
                            f"del_cp_conf_{cp['id']}", "删除自定义平台",
                            f"确定要删除自定义平台「{pname}」吗？\n\n注意：如果有账号正在使用该平台，需要先迁移或删除相关账号。",
                            confirm_label="删除", danger=True,
                            on_confirm=lambda pk=pkey, pn=pname: _do_delete_platform(pk, pn)
                        )
        else:
            st.info("暂无自定义平台")
        st.markdown('</div>', unsafe_allow_html=True)

    # 新建账号（弹窗模式）
    na_col, _na_sp = st.columns([1, 3])
    with na_col:
        if st.button("➕ 新建账号", key="open_new_account_modal", type="primary", use_container_width=True):
            new_account_modal(list(all_platforms.keys()))

    # 账号列表（含平台筛选）
    st.markdown("---")
    list_header_col1, list_header_col2 = st.columns([3, 2])
    with list_header_col1:
        st.subheader("📋 账号列表")
    with list_header_col2:
        filter_options = ["全部平台"] + list(all_platforms.values())
        filter_keys = [""] + list(all_platforms.keys())
        selected_filter_label = st.selectbox(
            "🔍 按平台筛选",
            filter_options,
            index=0,
            key="account_platform_filter",
            help="选择平台以筛选账号列表"
        )
        selected_filter_key = filter_keys[filter_options.index(selected_filter_label)]

    accounts = _cached_accounts()
    if not accounts:
        st.info("暂无账号，请点击上方'新建账号'添加")
    else:
        # 应用筛选
        if selected_filter_key:
            filtered_accounts = [a for a in accounts if a['platform'] == selected_filter_key]
        else:
            filtered_accounts = accounts

        if not filtered_accounts:
            st.info(f"暂无「{selected_filter_label}」平台的账号")
        else:
            for acc in filtered_accounts:
                p_icon = get_platform_icon(acc['platform'])
                with st.expander(f"{p_icon} {acc['account_name']} ({acc['platform_label']})"):
                    col1, col2, col3 = st.columns([3, 1, 1])
                    with col1:
                        st.markdown(f"**账号描述**: {acc['account_desc'] or '无'}")
                        last_date = acc['updated_at'] or acc['created_at'] or '未更新'
                        st.markdown(f"**最近更新**: {last_date}")
                    with col2:
                        if st.button("✏️ 编辑", key=f"edit_acc_{acc['id']}"):
                            edit_account_modal(acc)
                    with col3:
                        if st.button("🗑️ 删除", key=f"del_acc_{acc['id']}"):
                            trigger_confirm(f"del_acc_{acc['id']}")

                    # 删除确认对话框
                    cfm = confirm_dialog(
                        f"del_acc_{acc['id']}",
                        "删除账号",
                        f"确定要删除账号「{acc['account_name']}」吗？该操作不可撤销，关联的任务和作品数据可能受到影响。",
                        confirm_label="删除", danger=True
                    )
                    if cfm is True:
                        account_mgr.delete_account(acc['id'])
                        st.success(f"已删除账号: {acc['account_name']}")
                        st.cache_data.clear()
                        st.rerun()


# ==================== 页面：任务规划 ====================

def render_task_page():
    st.markdown('<h1 class="main-header">📋 任务规划</h1>', unsafe_allow_html=True)

    today = date.today()

    # ===== 日期筛选组件（卡片布局） =====
    st.markdown('<div class="filter-card">', unsafe_allow_html=True)
    st.markdown('<div class="filter-card-header">📅 时间筛选</div>', unsafe_allow_html=True)

    # 应用延迟更新
    _apply_pending_widget_updates()

    if 'date_filter_mode' not in st.session_state:
        st.session_state['date_filter_mode'] = "single"

    old_single = st.session_state.pop('task_single_date', None)
    old_start = st.session_state.pop('range_start', None)
    old_end = st.session_state.pop('range_end', None)
    if old_single is not None and 'filt_date_start' not in st.session_state:
        st.session_state['filt_date_start'] = old_single
    if old_start is not None and 'filt_date_start' not in st.session_state:
        st.session_state['filt_date_start'] = old_start
    if old_end is not None and 'filt_date_end' not in st.session_state:
        st.session_state['filt_date_end'] = old_end

    if 'filt_date_start' not in st.session_state:
        st.session_state['filt_date_start'] = today
    if 'filt_date_end' not in st.session_state:
        st.session_state['filt_date_end'] = today

    filt_col1, filt_col2, filt_col3, filt_col4 = st.columns([1, 2, 2, 2])

    with filt_col1:
        filter_mode = st.radio(
            "筛选模式",
            ["single", "range"],
            format_func=lambda x: {"single": "📅 单日", "range": "📆 日期范围"}.get(x),
            key="date_filter_mode",
            horizontal=False
        )

    with filt_col2:
        start_label = "选择日期" if filter_mode == "single" else "开始日期"
        date_start = st.date_input(
            start_label,
            value=st.session_state.get('filt_date_start', today),
            key="filt_date_start"
        )
        start_date_str = date_start.strftime('%Y-%m-%d')

    with filt_col3:
        date_end = st.date_input(
            "结束日期" if filter_mode == "range" else "结束日期（单日模式不使用）",
            value=st.session_state.get('filt_date_end', today),
            key="filt_date_end",
            disabled=(filter_mode == "single")
        )
        end_date_str = date_end.strftime('%Y-%m-%d')
        date_label = f"{start_date_str} 至 {end_date_str}" if filter_mode == "range" else start_date_str
        err_placeholder = st.empty()
        if filter_mode == "range" and date_end < date_start:
            err_placeholder.error("⚠️ 结束日期不能早于开始日期")

    with filt_col4:
        st.caption(" ")
        st.caption(" ")
        q1, q2, q3 = st.columns(3)
        with q1:
            if st.button("📅 今日", key="q_today", use_container_width=True):
                _queue_widget_update('filt_date_start', today)
                _queue_widget_update('filt_date_end', today)
                if filter_mode == "single":
                    _queue_widget_update('date_filter_mode', 'single')
                st.rerun()
        with q2:
            if st.button("📆 近7天", key="q_7d", use_container_width=True):
                _queue_widget_update('filt_date_start', today - timedelta(days=6))
                _queue_widget_update('filt_date_end', today)
                _queue_widget_update('date_filter_mode', 'range')
                st.rerun()
        with q3:
            if st.button("📆 近30天", key="q_30d", use_container_width=True):
                _queue_widget_update('filt_date_start', today - timedelta(days=29))
                _queue_widget_update('filt_date_end', today)
                _queue_widget_update('date_filter_mode', 'range')
                st.rerun()

    # 筛选状态 + 操作
    filter_badge_html = f'<div class="current-filter-badge">'
    filter_badge_html += f'当前筛选：{html_mod.escape(str(date_label))}'
    if filter_mode == "range":
        # 计算日期范围天数（包含首尾两天）
        try:
            start_d = datetime.strptime(str(start_date_str), '%Y-%m-%d').date()
            end_d = datetime.strptime(str(end_date_str), '%Y-%m-%d').date()
            range_days = (end_d - start_d).days + 1
            filter_badge_html += f' · 共 {range_days} 天'
        except ValueError:
            filter_badge_html += f' · 共 {_cached_summary_by_date_range(start_date_str, end_date_str).get("total_days", 0)} 天'
    filter_badge_html += '</div>'

    st.markdown('<div class="filter-card-submit">', unsafe_allow_html=True)
    badge_col, btn_col1, btn_col2 = st.columns([5, 1, 1])
    with badge_col:
        st.html(filter_badge_html)
    with btn_col1:
        if st.button("🔄 刷新", key="refresh_data", use_container_width=True):
            trigger_confirm("refresh_data")
    with btn_col2:
        if st.button("🧹 清除", key="clear_filter", use_container_width=True):
            trigger_confirm("clear_filter")
    st.markdown('</div>', unsafe_allow_html=True)

    # 刷新确认
    cfm = confirm_dialog(
        "refresh_data",
        "刷新数据",
        "确定要从数据库重新加载所有数据吗？这将清除当前缓存，可能需要短暂等待。",
        confirm_label="刷新"
    )
    if cfm is True:
        st.cache_data.clear()
        st.success("✅ 数据已刷新")
        st.rerun()

    # 清除筛选确认对话框
    cfm = confirm_dialog(
        "clear_filter",
        "清除筛选",
        f"确定要清除当前筛选条件并重置为「今日」吗？当前筛选：{date_label}",
        confirm_label="清除"
    )
    if cfm is True:
        _queue_widget_update('date_filter_mode', 'single')
        _queue_widget_update('filt_date_start', today)
        _queue_widget_update('filt_date_end', today)
        st.rerun()

    st.markdown('</div>', unsafe_allow_html=True)

    # ===== 统计卡片 =====
    if filter_mode == "single":
        stats = _cached_task_stats(start_date_str)
    else:
        stats = _cached_summary_by_date_range(start_date_str, end_date_str)

    # Row 1: 主统计
    c1, c2, c3 = st.columns(3)
    for col, cls, label, val in [
        (c1, "stat-card-purple", "📋 总任务", stats.get('total_tasks', 0)),
        (c2, "stat-card-green", "✅ 已完成", stats.get('completed_tasks', 0)),
        (c3, "stat-card-orange", "🔄 进行中", stats.get('in_progress_tasks', 0))
    ]:
        col.markdown(f'<div class="stat-card {cls}"><h3>{label}</h3><h2>{val}</h2></div>', unsafe_allow_html=True)

    # Row 2: 次级统计
    c4, c5, c6 = st.columns([1, 1, 1])
    c4.markdown(f'<div class="stat-card stat-card-gray"><h3>⬜ 未开始</h3><h2>{stats.get("not_started_tasks", 0)}</h3></div>', unsafe_allow_html=True)
    c5.markdown(f'<div class="stat-card stat-card-blue"><h3>📊 完成率</h3><h2>{stats.get("completion_rate", 0)}%</h2></div>', unsafe_allow_html=True)
    c6.markdown(f'<div class="stat-card stat-card-pink"><h3>🎯 计划总量</h3><h2>{stats.get("total_plan_quantity", 0)}</h2></div>', unsafe_allow_html=True)

    st.markdown("---")

    # 获取账号
    accounts = _cached_accounts()

    if not accounts:
        st.warning("⚠️ 请先到【👥 账号管理】创建账号，然后再创建任务")
    else:
        account_options = {a['id']: f"{a['account_name']} ({a['platform_label']})" for a in accounts}

        # 新建任务（弹窗模式；从选题库「生成任务」跳转时自动打开并预关联选题）
        _nt_col, _nt_sp = st.columns([1, 3])
        with _nt_col:
            if st.button("➕ 新建任务", key="open_new_task_modal", type="primary", use_container_width=True):
                new_task_modal(account_options, accounts, start_date_str)
        if st.session_state.get('pending_task_topic_id') is not None:
            new_task_modal(account_options, accounts, start_date_str)

    # 任务列表
    if filter_mode == "single":
        tasks = _cached_tasks_by_date(start_date_str)
        empty_msg = f"📭 {start_date_str} 暂无任务"
    else:
        tasks = _cached_tasks_by_date_range(start_date_str, end_date_str)
        empty_msg = f"📭 {start_date_str} 至 {end_date_str} 期间暂无任务"

    all_content_types = _cached_content_types()

    if not tasks:
        st.info(empty_msg)
    else:
        # 排序控件 - 默认按创建时间升序
        st.markdown("##### 🔀 排序与筛选")
        sort_col1, sort_col2, sort_col3, sort_col4 = st.columns([2, 1, 1, 2])

        with sort_col1:
            sort_field = st.selectbox(
                "📊 排序字段",
                ["created_at", "priority", "deadline", "status", "task_name", "plan_quantity"],
                format_func=lambda x: {
                    "created_at": "🕐 创建时间",
                    "priority": "🔴 优先级",
                    "deadline": "⏰ 截止日期",
                    "status": "✅ 完成状态",
                    "task_name": "📝 任务名称",
                    "plan_quantity": "📦 计划数量",
                }.get(x, x),
                key="task_sort_field"
            )

        with sort_col2:
            sort_order = st.selectbox(
                "🔽 排列方向",
                ["asc", "desc"],
                format_func=lambda x: {"asc": "↑ 升序", "desc": "↓ 降序"}.get(x, x),
                key="task_sort_order"
            )

        with sort_col3:
            show_overdue_only = st.checkbox("🚨 仅显示已过期", key="task_filter_overdue")

        with sort_col4:
            st.caption(
                f"💡 当前：按{ {
                    'priority':'优先级','deadline':'截止日期','created_at':'创建时间',
                    'status':'完成状态','task_name':'任务名称','plan_quantity':'计划数量'
                }.get(sort_field)}"
                f" {'↓ 降序' if sort_order == 'desc' else '↑ 升序'}"
                f"{' | 仅过期' if show_overdue_only else ''}"
            )

        # 应用排序
        sorted_tasks = tasks.copy()
        reverse = sort_order == "desc"

        if sort_field == "priority":
            sorted_tasks.sort(
                key=lambda t: (t.get('priority', 0), t.get('plan_date', '')),
                reverse=reverse
            )
        elif sort_field == "deadline":
            sorted_tasks.sort(
                key=lambda t: t.get('deadline') or ('9999-12-31 23:59:59' if not reverse else '0000-00-00 00:00:00'),
                reverse=reverse
            )
        elif sort_field == "created_at":
            sorted_tasks.sort(
                key=lambda t: t.get('created_at', ''),
                reverse=reverse
            )
        elif sort_field == "status":
            status_order = {'over_completed': 0, 'completed': 1, 'in_progress': 2, 'not_started': 3}
            sorted_tasks.sort(
                key=lambda t: status_order.get(t.get('status', ''), 99),
                reverse=reverse
            )
        elif sort_field == "task_name":
            sorted_tasks.sort(
                key=lambda t: t.get('task_name', ''),
                reverse=reverse
            )
        elif sort_field == "plan_quantity":
            sorted_tasks.sort(
                key=lambda t: t.get('plan_quantity', 0),
                reverse=reverse
            )

        # 过期筛选
        if show_overdue_only:
            now = datetime.now()
            sorted_tasks = [t for t in sorted_tasks
                           if t.get('deadline') and datetime.strptime(t['deadline'], '%Y-%m-%d %H:%M:%S') < now]

        # 去重：按任务ID + 名称组合确保每个任务只出现一次
        seen_task_keys = set()
        deduped_sorted_tasks = []
        for t in sorted_tasks:
            task_key = (t['task_name'], t.get('plan_date', ''))
            if task_key not in seen_task_keys:
                seen_task_keys.add(task_key)
                deduped_sorted_tasks.append(t)
        sorted_tasks = deduped_sorted_tasks

        if not sorted_tasks:
            st.info("没有符合条件的任务")
        else:
            # 统计过期/临期数量
            now = datetime.now()
            overdue_count = 0
            near_count = 0
            for t in sorted_tasks:
                if t.get('deadline'):
                    try:
                        dl = datetime.strptime(t['deadline'], '%Y-%m-%d %H:%M:%S')
                        diff_hours = (dl - now).total_seconds() / 3600
                        if diff_hours < 0:
                            overdue_count += 1
                        elif diff_hours < 24:
                            near_count += 1
                    except:
                        pass

            if overdue_count > 0 or near_count > 0:
                alert_msg = ""
                if overdue_count > 0:
                    alert_msg += f"🚨 **{overdue_count} 个任务已过期** "
                if near_count > 0:
                    alert_msg += f"⏰ **{near_count} 个任务将在24小时内到期**"
                st.warning(alert_msg)

            st.subheader(f"📋 {date_label} 任务列表 ({len(sorted_tasks)} 个)")

            # 构建查找字典以优化循环内查找性能
            acc_dict = {a['id']: a for a in accounts}
            ct_dict = {ct['id']: ct for ct in all_content_types}

            for idx, task in enumerate(sorted_tasks, 1):
                seq_num = idx
                acc_info = acc_dict.get(task['account_id'], {}) if task['account_id'] else {}
                acc_name = acc_info.get('account_name', '未关联')
                ct_info = ct_dict.get(task['content_type_id'], {}) if task['content_type_id'] else {}
                ct_name = ct_info.get('type_name', '未设置')
                prev_ct_info = ct_dict.get(task['previous_content_type_id']) if task['previous_content_type_id'] else None
                prev_ct_name = prev_ct_info.get('type_name') if prev_ct_info else None

                works = _cached_works_by_task(task['id'])
                work_count = len(works)

                # 截止时间状态计算
                deadline = task.get('deadline', '')
                now = datetime.now()
                dl_label = ""
                dl_class = "none"
                dl_icon = "⏰"
                reminder_info = ""

                if deadline:
                    try:
                        dl_dt = datetime.strptime(deadline, '%Y-%m-%d %H:%M:%S')
                        diff = dl_dt - now
                        diff_hours = diff.total_seconds() / 3600

                        if diff_hours < 0:
                            dl_class = "overdue"
                            dl_icon = "🚨"
                            hours_overdue = abs(diff_hours)
                            if hours_overdue >= 24:
                                dl_label = f"已过期 {hours_overdue/24:.1f}天"
                            else:
                                dl_label = f"已过期 {hours_overdue:.1f}小时"
                        elif diff_hours < 24:
                            dl_class = "near"
                            dl_icon = "⚠️"
                            if diff_hours < 1:
                                dl_label = f"{diff_hours*60:.0f}分钟后到期"
                            else:
                                dl_label = f"{diff_hours:.1f}小时后到期"
                        else:
                            dl_class = "normal"
                            dl_icon = "✅"
                            days_left = diff_hours / 24
                            dl_label = f"{days_left:.1f}天后到期"
                    except:
                        dl_label = deadline
                else:
                    dl_label = "未设置"

                # ========== 增强版任务卡片（HTML 容器：仅原始 HTML） ==========
                esc_task_name = html_mod.escape(str(task['task_name']))
                esc_ct_name = html_mod.escape(str(ct_name))
                esc_acc_name = html_mod.escape(str(acc_name))

                status_color = STATUS_COLORS.get(task['status'], '#95a5a6')
                status_label = STATUS_LABELS.get(task['status'], '')
                pct = min(100, (task['submitted_quantity'] / task['plan_quantity'] * 100) if task['plan_quantity'] > 0 else 0)

                # 进度条渐变颜色选择
                progress_gradient_cls = 'progress-gradient-normal'
                if dl_class == "overdue" and task['status'] not in ('completed', 'over_completed'):
                    progress_gradient_cls = 'progress-gradient-danger'
                elif dl_class == "near" and task['status'] not in ('completed', 'over_completed'):
                    progress_gradient_cls = 'progress-gradient-warning'
                elif task['status'] in ('completed', 'over_completed'):
                    progress_gradient_cls = 'progress-gradient-success'

                dl_tag_html = ""
                if deadline:
                    dl_tag_html = f'<span class="enhanced-deadline-tag {dl_class}">⏰ {html_mod.escape(str(deadline[:16]))}</span>'
                if dl_label and dl_class != "none":
                    dl_tag_html += f' <span class="enhanced-deadline-tag {dl_class}">{html_mod.escape(str(dl_label))}</span>'

                created_short = task.get('created_at', '')[:16].replace('T', ' ')
                plan_date_display = f' | 🗓️ {task.get("plan_date", "")}' if filter_mode == "range" else ""
                desc_short = html_mod.escape(str(task.get('task_description', ''))[:40])
                prev_html = f' | ⬅️ {html_mod.escape(str(prev_ct_name))}' if prev_ct_name else ''

                # 选题徽章（任务关联了 topic_id 时显示）
                topic_badge_html = ""
                _tid = task.get('topic_id')
                if _tid:
                    try:
                        _tp = topic_mgr.get_topic(_tid)
                        if _tp:
                            _tname = _tp.get('topic_title') or _tp.get('title') or f"#{_tid}"
                            topic_badge_html = (
                                f' | 💡 <span style="background:#f3e8ff;color:#7c3aed;'
                                f'padding:1px 6px;border-radius:8px;font-size:0.78em;">'
                                f'{html_mod.escape(str(_tname))}</span>'
                            )
                    except Exception:
                        pass

                # 进度条区域：无作品时不显示进度条
                progress_area = ""
                if work_count > 0:
                    progress_area = f'''
                    <div style="display:flex; align-items:center; gap:12px;">
                        <div class="task-progress-track" style="flex:1;">
                            <div class="task-progress-fill {progress_gradient_cls}" style="width:{pct}%;"></div>
                        </div>
                        <span style="font-size:0.78rem; color:#5a67d8; white-space:nowrap; font-weight:600;">{work_count}/{task['plan_quantity']} ({pct:.0f}%)</span>
                    </div>
                    '''
                else:
                    progress_area = f'''
                    <div style="display:flex; align-items:center; gap:12px;">
                        <div style="flex:1; height:6px; background:#e8ebf2; border-radius:3px;"></div>
                        <span style="font-size:0.78rem; color:#95a5a6; white-space:nowrap; font-weight:500;">待添加作品 {work_count}/{task['plan_quantity']}</span>
                    </div>
                    '''

                # 序号徽章
                seq_badge_html = f'''
                <div style="display:flex; align-items:center; justify-content:center; width:36px; height:36px; min-width:36px; border-radius:10px; background:linear-gradient(135deg, #667eea 0%, #764ba2 100%); color:white; font-weight:700; font-size:0.95rem; box-shadow:0 2px 8px rgba(102,126,234,0.3);">
                    {seq_num}
                </div>
                '''

                task_html = f"""
                <div class="enhanced-task-card" style="display:flex; align-items:flex-start; gap:12px;">
                    {seq_badge_html}
                    <div style="flex:1; min-width:0;">
                        <div style="display:flex; align-items:center; gap:10px; margin-bottom:6px; flex-wrap:wrap;">
                            <span style="font-size:1.05rem; font-weight:700; color:#2d3561;">{dl_icon} {esc_task_name}</span>
                            {dl_tag_html}
                            <span class="enhanced-status-badge" style="background:linear-gradient(135deg, {status_color} 0%, {status_color}dd 100%);">{status_label}</span>
                        </div>
                        <div style="display:flex; align-items:center; gap:8px; margin-bottom:6px; font-size:0.82rem; color:#5a67d8; flex-wrap:wrap;">
                            <span style="color:#6c757d;">👤 {esc_acc_name}</span>
                            <span style="color:#6c757d;">🎨 {esc_ct_name}</span>
                            {prev_html}
                            {topic_badge_html}
                            <span style="color:#6c757d;">🕐 {created_short}{plan_date_display}</span>
                            <span style="color:#6c757d;">📝 {desc_short}</span>
                        </div>
                        {progress_area}
                    </div>
                </div>
                """
                st.html(task_html)

                # ========== 作品列表（点击卡片展开） - 移至卡片下方 ==========
                if works:
                    with st.expander(f"📂 作品列表 ({len(works)} 条)", expanded=False):
                        batch_mode = st.checkbox("📋 批量操作模式", key=f"batch_mode_{task['id']}")

                        if batch_mode:
                            sel_col1, sel_col2, sel_col3 = st.columns([3, 1, 1])
                            with sel_col1:
                                selected_count = sum(1 for w in works if st.session_state.get(f'sel_work_{w["id"]}', False))
                                st.caption(f"已选择 {selected_count} / {len(works)} 条")
                            with sel_col2:
                                if st.button("全选", key=f"sel_all_{task['id']}", use_container_width=True):
                                    for w in works:
                                        st.session_state[f'sel_work_{w["id"]}'] = True
                                    st.rerun()
                            with sel_col3:
                                if st.button("全不选", key=f"sel_none_{task['id']}", use_container_width=True):
                                    for w in works:
                                        st.session_state[f'sel_work_{w["id"]}'] = False
                                    st.rerun()

                            if selected_count > 0:
                                batch_action_col1, batch_action_col2 = st.columns(2)
                                with batch_action_col1:
                                    if st.button(f"🗑️ 删除({selected_count})", key=f"batch_del_{task['id']}", type="primary", use_container_width=True):
                                        trigger_confirm(f"batch_del_{task['id']}")
                                with batch_action_col2:
                                    if st.button(f"📝 编辑({selected_count})", key=f"batch_edit_{task['id']}", use_container_width=True):
                                        trigger_confirm(f"batch_edit_{task['id']}")

                                cfm_del = confirm_dialog(
                                    f"batch_del_{task['id']}",
                                    "批量删除作品",
                                    f"确认要删除选中的 {selected_count} 条作品吗？此操作不可恢复！",
                                    confirm_label="删除",
                                    danger=True
                                )
                                if cfm_del is True:
                                    try:
                                        sel_ids = [w['id'] for w in works if st.session_state.get(f'sel_work_{w["id"]}', False)]
                                        deleted = work_mgr.batch_delete_works(sel_ids)
                                        if deleted > 0:
                                            new_count = work_mgr.get_works_count_by_task(task['id'])
                                            task_planner.update_submitted_quantity(task['id'], new_count)
                                            _cached_works_by_task.clear(task['id'])
                                            _cached_tasks_by_date.clear(str(task.get('plan_date', date.today())))
                                            st.toast(f"✅ 已删除 {deleted} 条作品", icon="🗑️")
                                            st.rerun()
                                    except Exception as e:
                                        st.error(f"❌ 批量删除异常: {str(e)}")

                                cfm_edit = confirm_dialog(
                                    f"batch_edit_{task['id']}",
                                    "批量编辑作品",
                                    f"将对选中的 {selected_count} 条作品进行批量编辑。确定继续吗？",
                                    confirm_label="编辑"
                                )
                                if cfm_edit is True:
                                    st.session_state[f'batch_editing_{task["id"]}'] = True
                                    st.rerun()

                        # 批量编辑表单
                        if st.session_state.get(f'batch_editing_{task["id"]}', False):
                            acc = next((a for a in accounts if a['id'] == task['account_id']), None)
                            platform = acc['platform'] if acc else 'douyin'
                            active_metrics = _cached_active_metrics(platform)

                            selected_works = [w for w in works if st.session_state.get(f'sel_work_{w["id"]}', False)]
                            st.markdown(f"#### 📝 批量编辑 {len(selected_works)} 条作品")

                            with st.expander("批量编辑设置", expanded=True):
                                update_title = st.checkbox("更新作品标题", key=f"be_title_{task['id']}")
                                new_title_prefix = st.text_input("新标题前缀", key=f"be_prefix_{task['id']}") if update_title else ""

                                update_publish = st.checkbox("更新发布时间", key=f"be_publish_{task['id']}")
                                be_publish_date = st.date_input("新发布日期", value=date.today(),
                                                                key=f"be_pd_{task['id']}") if update_publish else None
                                be_publish_time = st.time_input("新发布时间", value=datetime.now().time(),
                                                                key=f"be_pt_{task['id']}") if update_publish else None

                                update_data = st.checkbox("更新作品数据", key=f"be_data_{task['id']}")
                                be_wdata = {}
                                if update_data:
                                    be_wcols = st.columns(2)
                                    for idx, metric in enumerate(active_metrics):
                                        with be_wcols[idx % 2]:
                                            if metric['metric_type'] == 'number':
                                                be_wdata[metric['metric_key']] = st.number_input(
                                                    metric['metric_label'], min_value=0, value=0, step=1,
                                                    key=f"be_wdata_{task['id']}_{metric['metric_key']}"
                                                )
                                            elif metric['metric_type'] == 'percent':
                                                be_wdata[metric['metric_key']] = st.number_input(
                                                    metric['metric_label'], min_value=0.0, max_value=100.0, value=0.0, step=0.1,
                                                    key=f"be_wdata_{task['id']}_{metric['metric_key']}"
                                                )

                                be_col1, be_col2 = st.columns(2)
                                with be_col1:
                                    if st.button("✅ 应用更改", key=f"be_apply_{task['id']}", type="primary"):
                                        trigger_confirm(f"be_apply_{task['id']}")
                                with be_col2:
                                    if st.button("❌ 取消批量编辑", key=f"be_cancel_{task['id']}"):
                                        st.session_state[f'batch_editing_{task["id"]}'] = False
                                        st.rerun()

                                cfm_be = confirm_dialog(
                                    f"be_apply_{task['id']}",
                                    "应用批量更改",
                                    f"确认要对 {len(selected_works)} 条作品应用更改吗？",
                                    confirm_label="应用"
                                )
                                if cfm_be is True:
                                    try:
                                        sel_ids = [w['id'] for w in selected_works]
                                        batch_kwargs = {}
                                        if update_publish and be_publish_date and be_publish_time:
                                            batch_kwargs['publish_time'] = f"{be_publish_date} {be_publish_time.strftime('%H:%M:%S')}"
                                        if update_data and be_wdata:
                                            batch_kwargs['raw_data'] = json.dumps(be_wdata, ensure_ascii=False)

                                        updated = 0
                                        if batch_kwargs:
                                            updated += work_mgr.batch_update_works(sel_ids, **batch_kwargs)
                                        if update_title and new_title_prefix:
                                            for w in selected_works:
                                                if work_mgr.update_work(w['id'], work_title=f"{new_title_prefix}{w['work_title']}"):
                                                    updated += 1
                                        st.session_state[f'batch_editing_{task["id"]}'] = False
                                        if updated > 0:
                                            _cached_works_by_task.clear(task['id'])
                                            _cached_tasks_by_date.clear(str(task.get('plan_date', date.today())))
                                            st.toast(f"✅ 已更新 {updated} 条作品", icon="📝")
                                            st.rerun()
                                    except Exception as e:
                                        st.error(f"❌ 批量更新异常: {str(e)}")

                        # 作品列表显示
                        for i, work in enumerate(works, 1):
                            acc_info = next((a for a in accounts if a['id'] == task['account_id']), None)
                            platform = acc_info['platform'] if acc_info else 'douyin'

                            with st.expander(f"作品{i}: {work['work_title']}"):
                                wc1, wc2 = st.columns([5, 1])
                                with wc1:
                                    if batch_mode:
                                        sel_check = st.checkbox(
                                            "选择",
                                            value=st.session_state.get(f'sel_work_{work["id"]}', False),
                                            key=f"sel_work_{work['id']}"
                                        )

                                    pt = work.get('publish_time') or '未设置'
                                    st.markdown(f"🕐 {pt}")

                                    if work['raw_data']:
                                        data_parts = []
                                        for k, v in work['raw_data'].items():
                                            metric_label = next((m['metric_label'] for m in config_mgr.get_platform_metrics(platform) if m['metric_key'] == k), k)
                                            data_parts.append(f"`{metric_label}`: **{v}**")
                                        st.markdown(" | ".join(data_parts))

                                with wc2:
                                    if st.button("🗑️", key=f"del_work_{work['id']}"):
                                        work_mgr.delete_work(work['id'])
                                        new_count = work_mgr.get_works_count_by_task(task['id'])
                                        task_planner.update_submitted_quantity(task['id'], new_count)
                                        _cached_works_by_task.clear(task['id'])
                                        _cached_tasks_by_date.clear(str(task.get('plan_date', date.today())))
                                        st.rerun()

                # ========== Widget 容器：仅用于 Streamlit widget ==========
                is_completed = task['status'] in ('completed', 'over_completed')

                with st.container():
                    btn_col1, btn_col2, btn_col3, btn_col4 = st.columns([4, 1, 1, 1])
                    with btn_col2:
                        if st.button("✏️ 编辑", key=f"edit_dl_{task['id']}", use_container_width=True):
                            st.session_state[f'editing_dl_{task["id"]}'] = True
                    with btn_col3:
                        if st.button("🗑️", key=f"del_{task['id']}", use_container_width=True):
                            work_mgr.delete_works_by_task(task['id'])
                            task_planner.delete_task(task['id'])
                            st.cache_data.clear()
                            st.rerun()
                    with btn_col4:
                        if st.button("➕ 添加", key=f"add_work_{task['id']}", use_container_width=True):
                            if is_completed:
                                # 已完成任务 → 弹出继续完成提醒
                                st.session_state[f'completed_warn_{task["id"]}'] = True
                            elif work_count >= task['plan_quantity']:
                                # 超额完成提醒
                                st.session_state[f'over_warn_{task["id"]}'] = True
                            elif dl_class == "overdue":
                                # 已过期提醒
                                st.session_state[f'overdue_warn_{task["id"]}'] = True
                            else:
                                st.session_state[f'adding_work_{task["id"]}'] = True
                            st.rerun()

                # 编辑截止时间表单
                if st.session_state.get(f'editing_dl_{task["id"]}', False):
                    with st.expander(f"✏️ 编辑截止时间 - {task['task_name']}", expanded=True):
                        current_dl = task.get('deadline', '')
                        if current_dl:
                            try:
                                curr_dt = datetime.strptime(current_dl, '%Y-%m-%d %H:%M:%S')
                            except:
                                curr_dt = now
                        else:
                            curr_dt = now

                        edl_col1, edl_col2 = st.columns(2)
                        with edl_col1:
                            edl_date = st.date_input(
                                "截止日期",
                                value=curr_dt.date(),
                                key=f"edl_date_{task['id']}"
                            )
                        with edl_col2:
                            edl_time = st.time_input(
                                "截止时间",
                                value=curr_dt.time(),
                                key=f"edl_time_{task['id']}"
                            )
                        new_dl = f"{edl_date} {edl_time.strftime('%H:%M:%S')}"

                        edl_override = st.checkbox(
                            "允许设置过去时间",
                            key=f"edl_override_{task['id']}"
                        )
                        new_dl_dt = datetime.combine(edl_date, edl_time)
                        if new_dl_dt < now and not edl_override:
                            st.warning("⚠️ 新截止时间为过去时间，请勾选允许覆盖或调整时间")

                        edl_save_col1, edl_save_col2 = st.columns(2)
                        with edl_save_col1:
                            if st.button("💾 保存截止时间", key=f"edl_save_{task['id']}", type="primary"):
                                if new_dl_dt < now and not edl_override:
                                    st.error("不能保存过去时间作为截止时间")
                                else:
                                    trigger_confirm(f"edl_save_{task['id']}")

                        # 保存截止时间确认对话框
                        cfm = confirm_dialog(
                            f"edl_save_{task['id']}",
                            "修改截止时间",
                            f"确认将任务「{task['task_name']}」的截止时间修改为 {new_dl} 吗？",
                            confirm_label="保存"
                        )
                        if cfm is True:
                            task_planner.update_task(task['id'], deadline=new_dl)
                            st.cache_data.clear()
                            st.session_state[f'editing_dl_{task["id"]}'] = False
                            st.success(f"截止时间已更新为: {new_dl}")
                            st.rerun()
                        with edl_save_col2:
                            if st.button("❌ 取消", key=f"edl_cancel_{task['id']}"):
                                st.session_state[f'editing_dl_{task["id"]}'] = False
                                st.rerun()

                # ========== 超额/过期/完成提醒对话框 ==========
                # 已完成提醒
                if st.session_state.get(f'completed_warn_{task["id"]}', False):
                    st.info(f"✅ 任务「{task['task_name']}」已标记为「{status_label}」，继续添加作品将追加到已完成任务中")
                    cw_col1, cw_col2 = st.columns(2)
                    with cw_col1:
                        if st.button("✅ 继续添加", key=f"cw_continue_{task['id']}", type="primary", use_container_width=True):
                            st.session_state[f'completed_warn_{task["id"]}'] = False
                            st.session_state[f'adding_work_{task["id"]}'] = True
                            st.rerun()
                    with cw_col2:
                        if st.button("❌ 取消", key=f"cw_cancel_{task['id']}", use_container_width=True):
                            st.session_state[f'completed_warn_{task["id"]}'] = False
                            st.rerun()

                if st.session_state.get(f'over_warn_{task["id"]}', False):
                    st.warning(f"⚠️ 任务「{task['task_name']}」已达到计划数量 ({work_count}/{task['plan_quantity']})，继续添加将标记为「超额完成」")
                    ow_col1, ow_col2 = st.columns(2)
                    with ow_col1:
                        if st.button("✅ 继续添加（超额完成）", key=f"ow_continue_{task['id']}", type="primary", use_container_width=True):
                            st.session_state[f'over_warn_{task["id"]}'] = False
                            st.session_state[f'adding_work_{task["id"]}'] = True
                            st.rerun()
                    with ow_col2:
                        if st.button("❌ 取消", key=f"ow_cancel_{task['id']}", use_container_width=True):
                            st.session_state[f'over_warn_{task["id"]}'] = False
                            st.rerun()

                if st.session_state.get(f'overdue_warn_{task["id"]}', False):
                    st.warning(f"🚨 任务「{task['task_name']}」已过期（{dl_label}），继续添加将标记为「逾期完成」")
                    od_col1, od_col2 = st.columns(2)
                    with od_col1:
                        if st.button("✅ 继续添加（逾期完成）", key=f"od_continue_{task['id']}", type="primary", use_container_width=True):
                            st.session_state[f'overdue_warn_{task["id"]}'] = False
                            st.session_state[f'adding_work_{task["id"]}'] = True
                            st.rerun()
                    with od_col2:
                        if st.button("❌ 取消", key=f"od_cancel_{task['id']}", use_container_width=True):
                            st.session_state[f'overdue_warn_{task["id"]}'] = False
                            st.rerun()

                # ========== 批量添加快捷按钮（紧凑行内布局） ==========
                with st.container():
                    if st.button("📦 批量添加作品", key=f"batch_add_work_{task['id']}", use_container_width=True):
                        if is_completed:
                            st.session_state[f'completed_warn_{task["id"]}'] = True
                        elif work_count >= task['plan_quantity']:
                            st.session_state[f'over_warn_{task["id"]}'] = True
                        elif dl_class == "overdue":
                            st.session_state[f'overdue_warn_{task["id"]}'] = True
                        else:
                            st.session_state[f'batch_adding_work_{task["id"]}'] = True
                        st.rerun()

                # ========== 单条作品录入表单 ==========
                if st.session_state.get(f'adding_work_{task["id"]}', False):
                    acc = next((a for a in accounts if a['id'] == task['account_id']), None)
                    platform = acc['platform'] if acc else 'douyin'
                    active_metrics = _cached_active_metrics(platform)
                    platform_label = acc['platform_label'] if acc else platform

                    task_ct = next((ct for ct in all_content_types if ct['id'] == task['content_type_id']), None)
                    task_ct_name = task_ct['type_name'] if task_ct else '未设置'

                    with st.expander(f"📝 录入作品数据", expanded=True):
                        lock_col1, lock_col2 = st.columns(2)
                        with lock_col1:
                            st.markdown(f"🎯 **所属平台**: {platform_label} 🔒")
                        with lock_col2:
                            st.markdown(f"🎨 **作品类型**: {task_ct_name} 🔒")

                        w_title = st.text_input("作品标题/标识", placeholder="如：第1条/测试版", key=f"w_title_{task['id']}")

                        date_col, time_col = st.columns(2)
                        with date_col:
                            w_publish_date = st.date_input("发布日期", value=date.today(), key=f"w_pd_{task['id']}")
                        with time_col:
                            w_publish_time = st.time_input("发布时间", value=datetime.now().time(), key=f"w_pt_{task['id']}")
                        w_publish_dt = f"{w_publish_date} {w_publish_time.strftime('%H:%M:%S')}"

                        w_data = {}
                        wcols = st.columns(2)
                        for idx, metric in enumerate(active_metrics):
                            with wcols[idx % 2]:
                                if metric['metric_type'] == 'number':
                                    w_data[metric['metric_key']] = st.number_input(
                                        metric['metric_label'], min_value=0, value=0, step=1,
                                        key=f"w_data_{task['id']}_{metric['metric_key']}"
                                    )
                                elif metric['metric_type'] == 'percent':
                                    w_data[metric['metric_key']] = st.number_input(
                                        metric['metric_label'], min_value=0.0, max_value=100.0, value=0.0, step=0.1,
                                        key=f"w_data_{task['id']}_{metric['metric_key']}"
                                    )

                        wcol3, wcol4 = st.columns(2)
                        with wcol3:
                            if st.button("✅ 保存作品", key=f"save_work_{task['id']}", type="primary"):
                                if not w_title.strip():
                                    st.error("请输入作品标题")
                                else:
                                    trigger_confirm(f"save_work_{task['id']}")

                        # ===== 视频上传（用 container 分组避免 React DOM 冲突） =====
                        with st.container():
                            st.divider()
                            st.markdown("**🎬 视频上传（可选）**")
                            uploaded_video = st.file_uploader(
                                "选择视频文件",
                                type=['mp4', 'mov', 'avi', 'mkv', 'webm', 'flv', 'wmv', 'm4v'],
                                key=f"w_video_{task['id']}",
                                help="支持 MP4/MOV/AVI/MKV/WebM 等格式，无大小限制"
                            )
                            if uploaded_video is not None:
                                video_bytes = uploaded_video.getvalue()
                                video_size_mb = len(video_bytes) / (1024 * 1024)
                                st.success(f"📹 已选择视频: **{uploaded_video.name}** ({video_size_mb:.2f} MB)")
                                # 预览
                                st.video(video_bytes)

                        cfm = confirm_dialog(
                            f"save_work_{task['id']}",
                            "保存作品",
                            f"确认要添加作品「{w_title.strip()}」到任务「{task['task_name']}」吗？",
                            confirm_label="保存"
                        )
                        if cfm is True:
                            if not w_title.strip():
                                st.error("请输入作品标题")
                            else:
                                try:
                                    # 保存视频文件（如有）
                                    vid_rel_path = ''
                                    vid_size = 0
                                    if uploaded_video is not None:
                                        acc_name = acc['account_name'] if acc else ''
                                        vid_rel_path, vid_size, _ext = save_video_file(
                                            uploaded_video,
                                            account_id=task['account_id'],
                                            account_name=acc_name
                                        )
                                        if not vid_rel_path:
                                            st.error("❌ 视频保存失败，请重试")
                                            logger.error(f"视频保存失败: {uploaded_video.name}")

                                    wid = work_mgr.create_work(
                                        task_id=task['id'],
                                        work_title=w_title.strip(),
                                        content_type_id=task['content_type_id'],
                                        publish_time=w_publish_dt,
                                        raw_data=json.dumps(w_data, ensure_ascii=False),
                                        video_path=vid_rel_path,
                                        video_size=vid_size
                                    )
                                    if wid:
                                        new_count = work_mgr.get_works_count_by_task(task['id'])
                                        task_planner.update_submitted_quantity(task['id'], new_count)
                                        # 选题→作品联动：作品提交后推进选题状态为「已发布」
                                        if task.get('topic_id'):
                                            try:
                                                _tp = topic_mgr.get_topic(task['topic_id'])
                                                if _tp and _tp.get('status') in ('idea', 'planned', 'creating'):
                                                    topic_mgr.update_topic(task['topic_id'], status='published')
                                            except Exception:
                                                pass
                                        st.session_state[f'adding_work_{task["id"]}'] = False
                                        # 清除缓存确保刷新
                                        _cached_works_by_task.clear(task['id'])
                                        _cached_tasks_by_date.clear(str(task.get('plan_date', date.today())))
                                        st.toast(f"✅ 作品「{w_title.strip()}」添加成功！共 {new_count} 条", icon="✅")
                                        st.rerun()
                                    else:
                                        st.error("❌ 作品保存失败，请检查数据是否正确")
                                except Exception as e:
                                    st.error(f"❌ 保存异常: {str(e)}")
                                    logger.error(f"保存作品失败: {e}")
                        with wcol4:
                            if st.button("❌ 取消", key=f"cancel_work_{task['id']}"):
                                st.session_state[f'adding_work_{task["id"]}'] = False
                                st.rerun()

                # ========== 批量添加作品表单 ==========
                if st.session_state.get(f'batch_adding_work_{task["id"]}', False):
                    acc = next((a for a in accounts if a['id'] == task['account_id']), None)
                    platform = acc['platform'] if acc else 'douyin'
                    active_metrics = _cached_active_metrics(platform)
                    platform_label = acc['platform_label'] if acc else platform

                    task_ct = next((ct for ct in all_content_types if ct['id'] == task['content_type_id']), None)
                    task_ct_name = task_ct['type_name'] if task_ct else '未设置'

                    with st.expander(f"📦 批量添加作品", expanded=True):
                        lock_col1, lock_col2 = st.columns(2)
                        with lock_col1:
                            st.markdown(f"🎯 **所属平台**: {platform_label} 🔒")
                        with lock_col2:
                            st.markdown(f"🎨 **作品类型**: {task_ct_name} 🔒")

                        batch_count = st.number_input("添加数量", min_value=1, max_value=50, value=5, step=1,
                                                      key=f"batch_count_{task['id']}")
                        batch_title_prefix = st.text_input("标题前缀", placeholder="如：第", value="第",
                                                          key=f"batch_prefix_{task['id']}")
                        batch_title_suffix = st.text_input("标题后缀", placeholder="如：条", value="条",
                                                          key=f"batch_suffix_{task['id']}")
                        batch_start_num = st.number_input("起始编号", min_value=1, value=1, step=1,
                                                           key=f"batch_start_{task['id']}")
                        batch_publish_date = st.date_input("统一发布日期", value=date.today(),
                                                            key=f"batch_pd_{task['id']}")
                        batch_publish_time = st.time_input("统一发布时间", value=datetime.now().time(),
                                                           key=f"batch_pt_{task['id']}")
                        batch_publish_dt = f"{batch_publish_date} {batch_publish_time.strftime('%H:%M:%S')}"

                        st.markdown("**📊 默认数据模板（所有作品共用）**")
                        batch_wdata = {}
                        bwcols = st.columns(2)
                        for idx, metric in enumerate(active_metrics):
                            with bwcols[idx % 2]:
                                if metric['metric_type'] == 'number':
                                    batch_wdata[metric['metric_key']] = st.number_input(
                                        metric['metric_label'], min_value=0, value=0, step=1,
                                        key=f"batch_wdata_{task['id']}_{metric['metric_key']}"
                                    )
                                elif metric['metric_type'] == 'percent':
                                    batch_wdata[metric['metric_key']] = st.number_input(
                                        metric['metric_label'], min_value=0.0, max_value=100.0, value=0.0, step=0.1,
                                        key=f"batch_wdata_{task['id']}_{metric['metric_key']}"
                                    )

                        bwcol3, bwcol4 = st.columns(2)
                        with bwcol3:
                            if st.button("✅ 批量保存", key=f"batch_save_{task['id']}", type="primary"):
                                trigger_confirm(f"batch_save_{task['id']}")

                        cfm = confirm_dialog(
                            f"batch_save_{task['id']}",
                            "批量保存作品",
                            f"确认要一次性添加 {batch_count} 条作品到任务「{task['task_name']}」吗？",
                            confirm_label="批量保存"
                        )
                        if cfm is True:
                            try:
                                batch_titles = [
                                    f"{batch_title_prefix}{batch_start_num + i}{batch_title_suffix}"
                                    for i in range(int(batch_count))
                                ]
                                success_count = work_mgr.batch_create_works(
                                    task_id=task['id'],
                                    titles=batch_titles,
                                    content_type_id=task['content_type_id'],
                                    publish_time=batch_publish_dt,
                                    raw_data=json.dumps(batch_wdata, ensure_ascii=False)
                                )
                                if success_count > 0:
                                    new_count = work_mgr.get_works_count_by_task(task['id'])
                                    task_planner.update_submitted_quantity(task['id'], new_count)
                                    # 选题→作品联动：作品提交后推进选题状态为「已发布」
                                    if task.get('topic_id'):
                                        try:
                                            _tp = topic_mgr.get_topic(task['topic_id'])
                                            if _tp and _tp.get('status') in ('idea', 'planned', 'creating'):
                                                topic_mgr.update_topic(task['topic_id'], status='published')
                                        except Exception:
                                            pass
                                    st.session_state[f'batch_adding_work_{task["id"]}'] = False
                                    # 清除缓存确保刷新
                                    _cached_works_by_task.clear(task['id'])
                                    _cached_tasks_by_date.clear(str(task.get('plan_date', date.today())))
                                    st.toast(f"✅ 成功添加 {success_count} 条作品！共 {new_count} 条", icon="✅")
                                    st.rerun()
                                else:
                                    st.error("❌ 批量保存失败")
                            except Exception as e:
                                st.error(f"❌ 批量保存异常: {str(e)}")
                                logger.error(f"批量保存作品失败: {e}")
                        with bwcol4:
                            if st.button("❌ 取消", key=f"batch_cancel_{task['id']}"):
                                st.session_state[f'batch_adding_work_{task["id"]}'] = False
                                st.rerun()

                # ==================== 页面：运营诊断 ====================

def render_diagnosis_page():
    st.markdown('<h1 class="main-header">🔍 运营诊断</h1>', unsafe_allow_html=False)

    # ===== 运营诊断 - 筛选卡片 =====
    st.markdown('<div class="filter-card">', unsafe_allow_html=True)
    st.markdown('<div class="filter-card-header">🔍 诊断筛选</div>', unsafe_allow_html=True)

    ai_service = get_ai_service()
    ai_configured = ai_service.is_configured()
    today = date.today()

    _apply_pending_widget_updates()

    if 'diag_date_start' not in st.session_state:
        st.session_state['diag_date_start'] = today
    if 'diag_date_end' not in st.session_state:
        st.session_state['diag_date_end'] = today

    col_flt, col_dstart, col_dend, col_mode, col_stat = st.columns([1, 1, 1, 1, 2])
    with col_flt:
        diag_filter_mode = st.radio(
            "筛选模式",
            ["single", "range"],
            format_func=lambda x: {"single": "📅 单日", "range": "📆 日期范围"}.get(x),
            key="diag_filter_mode",
            horizontal=False
        )
    with col_dstart:
        start_label = "诊断日期" if diag_filter_mode == "single" else "开始日期"
        drs = st.date_input(start_label, value=st.session_state['diag_date_start'], key="diag_date_start")
    with col_dend:
        end_label = "结束日期" if diag_filter_mode == "range" else "结束日期（单日不使用）"
        dre = st.date_input(end_label, value=st.session_state['diag_date_end'], key="diag_date_end",
                            disabled=(diag_filter_mode == "single"))
    with col_mode:
        diag_mode = st.radio(
            "诊断模式",
            ["📋 规则诊断", "🤖 AI诊断"],
            horizontal=False,
            key="diag_mode"
        )
    with col_stat:
        if diag_mode == "🤖 AI诊断" and not ai_configured:
            st.warning("⚠️ AI未配置，请先在'总配置'页面设置API Key")
        elif diag_mode == "🤖 AI诊断":
            st.success(f"✅ AI已配置 | 模型: {ai_service.config['model_name']}")

    diag_start = drs.strftime('%Y-%m-%d')
    diag_end = dre.strftime('%Y-%m-%d')
    if diag_filter_mode == "single":
        diag_date_label = diag_start
    else:
        diag_date_label = f"{diag_start} 至 {diag_end}"
        if dre < drs:
            st.error("⚠️ 结束日期不能早于开始日期")

    # 筛选徽章
    badge_html = f'<div class="current-filter-badge">筛选：{html_mod.escape(str(diag_date_label))}</div>'
    st.markdown('<div class="filter-card-submit">', unsafe_allow_html=True)
    st.html(badge_html)
    st.markdown('</div>', unsafe_allow_html=True)

    st.markdown('</div>', unsafe_allow_html=True)

    # 获取数据
    if diag_filter_mode == "single":
        tasks = _cached_tasks_by_date(diag_start)
    else:
        tasks = _cached_tasks_by_date_range(diag_start, diag_end)
    accounts = _cached_accounts()
    all_content_types = _cached_content_types()

    if not tasks:
        st.warning(f"📅 {diag_date_label} 暂无任务，请先在'任务规划'中创建任务")
        return

    # 统计概览
    total_works = 0
    works_with_data = 0
    for task in tasks:
        works = _cached_works_by_task(task['id'])
        total_works += len(works)
        works_with_data += sum(1 for w in works if w['raw_data'])

    st.markdown(f"📅 **{diag_date_label}** 共有 **{len(tasks)}** 个任务，**{total_works}** 条作品，其中 **{works_with_data}** 条已录入数据")

    if total_works == 0:
        st.warning("暂无作品数据，请先在'任务规划'中添加作品")
        return

    st.markdown("---")

    # ==================== 任务列表（含作品） ====================
    st.markdown("## 📋 任务详情与作品列表")

    # 全局筛选控件
    flt_col1, flt_col2, flt_col3, flt_col4 = st.columns([1, 1, 1, 1])
    with flt_col1:
        status_options = [
            ("all", "全部"),
            ("not_started", "⬜ 未开始"),
            ("in_progress", "🔄 进行中"),
            ("completed", "✅ 已完成"),
            ("over_completed", "🎉 超额完成"),
        ]
        task_filter_status = st.selectbox(
            "🔍 任务状态筛选",
            [s[0] for s in status_options],
            format_func=lambda x: dict(status_options)[x],
            key="diag_task_flt_status"
        )
    with flt_col2:
        task_search = st.text_input("🔎 搜索任务名称", placeholder="输入关键词搜索...", key="diag_task_search")
    with flt_col3:
        diag_sort_field = st.selectbox(
            "📊 排序字段",
            ["priority", "deadline", "created_at", "status", "task_name"],
            format_func=lambda x: {
                "priority": "🔴 优先级",
                "deadline": "⏰ 截止日期",
                "created_at": "🕐 创建时间",
                "status": "✅ 完成状态",
                "task_name": "📝 任务名称"
            }.get(x, x),
            key="diag_task_sort_field"
        )
    with flt_col4:
        diag_sort_order = st.selectbox(
            "🔽 排列方向",
            ["desc", "asc"],
            format_func=lambda x: {"desc": "↓ 降序", "asc": "↑ 升序"}.get(x, x),
            key="diag_task_sort_order"
        )

    # 筛选和排序
    filtered_tasks = tasks.copy()
    if task_filter_status != "all":
        filtered_tasks = [t for t in filtered_tasks if t['status'] == task_filter_status]
    if task_search:
        filtered_tasks = [t for t in filtered_tasks if task_search.lower() in t['task_name'].lower()]

    diag_reverse = diag_sort_order == "desc"
    if diag_sort_field == "priority":
        filtered_tasks.sort(key=lambda t: t.get('priority', 0), reverse=diag_reverse)
    elif diag_sort_field == "deadline":
        filtered_tasks.sort(key=lambda t: t.get('deadline') or ('9999-12-31 23:59:59' if not diag_reverse else '0000-00-00 00:00:00'), reverse=diag_reverse)
    elif diag_sort_field == "created_at":
        filtered_tasks.sort(key=lambda t: t.get('created_at', ''), reverse=diag_reverse)
    elif diag_sort_field == "status":
        status_ord = {'over_completed': 0, 'completed': 1, 'in_progress': 2, 'not_started': 3}
        filtered_tasks.sort(key=lambda t: status_ord.get(t.get('status',''), 99), reverse=diag_reverse)
    elif diag_sort_field == "task_name":
        filtered_tasks.sort(key=lambda t: t.get('task_name',''), reverse=diag_reverse)

    # 去重：按任务ID + 名称组合确保每个任务只出现一次
    seen_diag_keys = set()
    deduped_filtered_tasks = []
    for t in filtered_tasks:
        task_key = (t['task_name'], t.get('plan_date', ''))
        if task_key not in seen_diag_keys:
            seen_diag_keys.add(task_key)
            deduped_filtered_tasks.append(t)
    filtered_tasks = deduped_filtered_tasks

    if not filtered_tasks:
        st.info("没有符合筛选条件的任务")
    else:
        # 构建查找字典
        diag_acc_dict = {a['id']: a for a in accounts}
        diag_ct_dict = {ct['id']: ct for ct in all_content_types}

        for diag_idx, task in enumerate(filtered_tasks, 1):
            acc_info_d = diag_acc_dict.get(task['account_id'], {}) if task['account_id'] else {}
            acc_name = acc_info_d.get('account_name', '未关联')
            acc_platform = acc_info_d.get('platform', '')
            ct_info_d = diag_ct_dict.get(task['content_type_id'], {}) if task['content_type_id'] else {}
            ct_name = ct_info_d.get('type_name', '未设置')

            works = _cached_works_by_task(task['id'])
            work_count = len(works)
            works_with_data_count = sum(1 for w in works if w.get('raw_data') and w['raw_data'] != {})

            # 优先级显示
            priority = task.get('priority', 0)
            if priority >= 2:
                priority_cls = "priority-high"
                priority_label = "🔴 高"
            elif priority == 1:
                priority_cls = "priority-medium"
                priority_label = "🟡 中"
            else:
                priority_cls = "priority-low"
                priority_label = "🟢 低"

            status_color = STATUS_COLORS.get(task['status'], '#95a5a6')
            status_label = STATUS_LABELS.get(task['status'], task['status'])

            # 进度
            pct = min(100, (task['submitted_quantity'] / task['plan_quantity'] * 100) if task['plan_quantity'] > 0 else 0)

            # 构建任务卡片 - 含截止时间状态
            deadline_val = task.get('deadline', '')
            now = datetime.now()
            dl_badge_html = ""
            progress_color = status_color

            if deadline_val:
                try:
                    dl_dt = datetime.strptime(deadline_val, '%Y-%m-%d %H:%M:%S')
                    diff_hours = (dl_dt - now).total_seconds() / 3600
                    if diff_hours < 0:
                        dl_badge_html = f'<span class="enhanced-deadline-tag overdue">🚨 已过期 {abs(diff_hours)/24:.1f}天</span>'
                        if task['status'] not in ('completed', 'over_completed'):
                            progress_color = '#e74c3c'
                    elif diff_hours < 24:
                        dl_badge_html = f'<span class="enhanced-deadline-tag near">⚠️ {diff_hours:.1f}小时后到期</span>'
                        if task['status'] not in ('completed', 'over_completed'):
                            progress_color = '#f39c12'
                    else:
                        dl_badge_html = f'<span class="enhanced-deadline-tag normal">✅ {diff_hours/24:.1f}天后到期</span>'
                except:
                    dl_badge_html = f'<span class="enhanced-deadline-tag none">⏰ {html_mod.escape(str(deadline_val))}</span>'
            else:
                dl_badge_html = f'<span class="enhanced-deadline-tag none">⏰ 未设截止</span>'

            created_info = f"📅 创建: {html_mod.escape(str(task.get('created_at', '未知')))[:10]}"
            plan_date_info = f"🗓️ 计划日期: {html_mod.escape(str(task.get('plan_date', '')))}" if diag_filter_mode == "range" else ""

            # 对所有动态数据进行HTML转义，防止特殊字符破坏HTML结构
            esc_task_name = html_mod.escape(str(task['task_name']))
            esc_ct_name = html_mod.escape(str(ct_name))
            esc_acc_name = html_mod.escape(str(acc_name))
            esc_task_desc = html_mod.escape(str(task.get('task_description', ''))[:50])

            # 进度条渐变颜色选择
            progress_gradient_cls = 'progress-gradient-normal'
            dl_class = "none"
            if deadline_val:
                try:
                    dl_dt_check = datetime.strptime(deadline_val, '%Y-%m-%d %H:%M:%S')
                    diff_hours_check = (dl_dt_check - now).total_seconds() / 3600
                    if diff_hours_check < 0:
                        dl_class = "overdue"
                    elif diff_hours_check < 24:
                        dl_class = "near"
                    else:
                        dl_class = "normal"
                except:
                    pass

            if dl_class == "overdue" and task['status'] not in ('completed', 'over_completed'):
                progress_gradient_cls = 'progress-gradient-danger'
            elif dl_class == "near" and task['status'] not in ('completed', 'over_completed'):
                progress_gradient_cls = 'progress-gradient-warning'
            elif task['status'] in ('completed', 'over_completed'):
                progress_gradient_cls = 'progress-gradient-success'

            # 进度条区域（与任务规划页一致）
            progress_area_diag = ""
            if work_count > 0:
                progress_area_diag = f'''
                <div style="display:flex; align-items:center; gap:12px;">
                    <div class="task-progress-track" style="flex:1;">
                        <div class="task-progress-fill {progress_gradient_cls}" style="width:{pct}%;"></div>
                    </div>
                    <span style="font-size:0.78rem; color:#5a67d8; white-space:nowrap; font-weight:600;">{work_count}/{task['plan_quantity']} ({pct:.0f}%)</span>
                </div>
                '''
            else:
                progress_area_diag = f'''
                <div style="display:flex; align-items:center; gap:12px;">
                    <div style="flex:1; height:6px; background:#e8ebf2; border-radius:3px;"></div>
                    <span style="font-size:0.78rem; color:#95a5a6; white-space:nowrap; font-weight:500;">待添加作品 {work_count}/{task['plan_quantity']}</span>
                </div>
                '''

            # 序号徽章
            diag_seq_badge_html = f'''
            <div style="display:flex; align-items:center; justify-content:center; width:36px; height:36px; min-width:36px; border-radius:10px; background:linear-gradient(135deg, #667eea 0%, #764ba2 100%); color:white; font-weight:700; font-size:0.95rem; box-shadow:0 2px 8px rgba(102,126,234,0.3);">
                {diag_idx}
            </div>
            '''

            task_html = f"""
            <div class="enhanced-task-card" style="display:flex; align-items:flex-start; gap:12px;">
                {diag_seq_badge_html}
                <div style="flex:1; min-width:0;">
                <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:6px;">
                    <span>{priority_label}</span>
                    <span style="font-weight:700; font-size:1rem; color:#2d3561;">{esc_task_name}</span>
                    <span class="enhanced-status-badge" style="background:linear-gradient(135deg, {status_color} 0%, {status_color}dd 100%);">{status_label}</span>
                    <span class="badge badge-type">🎨 {esc_ct_name}</span>
                    {dl_badge_html}
                </div>
                <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; font-size:0.78rem; color:#6c757d; margin-bottom:6px;">
                    <span>👤 {esc_acc_name}</span>
                    <span>📅 {html_mod.escape(str(task.get('created_at', '')))[:10]}</span>
                    {f'<span>🗓️ {html_mod.escape(str(task.get("plan_date", "")))}</span>' if diag_filter_mode == "range" else ''}
                    <span>📝 {esc_task_desc}</span>
                </div>
                {progress_area_diag}
                </div>
            </div>
            """

            # 渲染任务卡片HTML
            st.html(task_html)

            # 用container包裹expander和按钮，隔离widget组件树变化
            with st.container():
                with st.expander(f"📂 {task['task_name']} — {work_count} 条作品", expanded=False):

                    if not works:
                        st.info("该任务下暂无作品")
                    else:
                        # 作品排序与筛选控件（每个任务独立）
                        wrk_col1, wrk_col2, wrk_col3 = st.columns([2, 2, 3])
                        with wrk_col1:
                            wrk_sort = st.selectbox("📊 排序", ["按创建时间", "按作品名称"],
                                                    key=f"wrk_sort_{task['id']}")
                        with wrk_col2:
                            type_options = ["全部"] + list(set(
                                next((ct['type_name'] for ct in all_content_types if ct['id'] == w['content_type_id']), '未知')
                                for w in works
                            ))
                            wrk_type_filter = st.selectbox("🏷️ 类型筛选", type_options,
                                                           key=f"wrk_type_flt_{task['id']}")
                        with wrk_col3:
                            st.caption("💡 提示：点击诊断按钮可对该任务下所有作品执行诊断")

                        # 应用筛选
                        display_works = works.copy()
                        if wrk_type_filter != "全部":
                            display_works = [w for w in display_works
                                             if next((ct['type_name'] for ct in all_content_types if ct['id'] == w['content_type_id']), '未知') == wrk_type_filter]
                        if wrk_sort == "按创建时间":
                            display_works.sort(key=lambda w: w.get('created_at', ''), reverse=True)
                        elif wrk_sort == "按作品名称":
                            display_works.sort(key=lambda w: w.get('work_title', ''))

                        # 渲染作品列表
                        for work in display_works:
                            ct_name_w = next((ct['type_name'] for ct in all_content_types if ct['id'] == work['content_type_id']), '未知类型')
                            has_data = work.get('raw_data') and work['raw_data'] != {}
                            thumb_icon = "📄" if not work.get('thumbnail_path') else "🖼️"
                            file_size = work.get('file_size', 0)
                            if file_size >= 1024 * 1024:
                                size_str = f"{file_size / 1024 / 1024:.1f} MB"
                            elif file_size >= 1024:
                                size_str = f"{file_size / 1024:.1f} KB"
                            elif file_size > 0:
                                size_str = f"{file_size} B"
                            else:
                                size_str = "—"

                            creator = work.get('creator', '') or "系统"
                            created = work.get('created_at', '')[:16].replace('T', ' ')

                            data_badge_cls = "badge-status-done" if has_data else "badge-status-empty"
                            data_label = "✅ 已录入" if has_data else "⬜ 无数据"

                            thumb_style = f'background-image: url("{html_mod.escape(str(work.get("thumbnail_path", "")))}");' if work.get('thumbnail_path') else ''

                            # HTML转义作品数据
                            esc_work_title = html_mod.escape(str(work['work_title']))
                            esc_ct_name_w = html_mod.escape(str(ct_name_w))
                            esc_creator = html_mod.escape(str(creator))
                            esc_created = html_mod.escape(str(created))
                            esc_size_str = html_mod.escape(str(size_str))
                            esc_diag_signal = html_mod.escape(str(work.get('diagnosis_signal', '未诊断') or '未诊断'))
                            esc_diagnosed_at = html_mod.escape(str(work.get('diagnosed_at', '') or ''))

                            # 诊断时间显示
                            diag_time_display = ""
                            if work.get('diagnosed_at'):
                                try:
                                    dt = datetime.strptime(str(work['diagnosed_at']), '%Y-%m-%d %H:%M:%S')
                                    diag_time_display = f'<span class="diag-time" style="color:#888; font-size:0.7rem;">🕐 诊断于 {dt.strftime("%Y-%m-%d %H:%M")}</span>'
                                except:
                                    diag_time_display = f'<span class="diag-time" style="color:#888; font-size:0.7rem;">🕐 诊断于 {esc_diagnosed_at[:16]}</span>'

                            work_html = f"""
                            <div class="work-item">
                                <div class="work-thumb {('img' if work.get('thumbnail_path') else '')}" style="{thumb_style}">
                                    {'' if work.get('thumbnail_path') else thumb_icon}
                                </div>
                                <div class="work-info">
                                    <div class="work-title">{esc_work_title}</div>
                                    <div class="work-details">
                                        <span class="badge badge-type">🎨 {esc_ct_name_w}</span>
                                        <span class="badge {data_badge_cls}">{data_label}</span>
                                        <span>👤 {esc_creator}</span>
                                        <span>📅 {esc_created}</span>
                                        <span>📦 {esc_size_str}</span>
                                    </div>
                                    {diag_time_display}
                                </div>
                                <div class="work-actions">
                                    <span class="badge {'badge-status-done' if work.get('diagnosis_signal') else 'badge-status-empty'}">
                                        诊断: {esc_diag_signal}
                                    </span>
                                </div>
                            </div>
                            """
                            # HTML 容器：仅渲染作品卡片 HTML
                            with st.container():
                                st.html(work_html)

                            # Widget 容器：重新诊断按钮
                            if work.get('diagnosis_signal') and has_data:
                                with st.container():
                                    if st.button("🔄 重新诊断", key=f"rediag_{work['id']}", use_container_width=True):
                                        trigger_confirm(f"rediag_{work['id']}")

                                # 重新诊断确认对话框
                                cfm = confirm_dialog(
                                    f"rediag_{work['id']}",
                                    "重新诊断作品",
                                    f"确定要重新诊断作品「{work['work_title']}」吗？将覆盖当前诊断结果。",
                                    confirm_label="重新诊断"
                                )
                                if cfm is True:
                                    st.session_state[f'rediag_triggered_{work["id"]}'] = True

                # ========== 任务级操作（Widget 容器，无 st.html） ==========
                with st.container():
                    works_with_data_count = len([w for w in works if w.get('raw_data') and w['raw_data'] != {}])
                    can_diagnose = works_with_data_count > 0
                    btn_label = f"🔍 诊断本任务 ({works_with_data_count}条有数据)" if can_diagnose else f"🔍 诊断本任务 (无有效数据)"
                    if st.button(btn_label, key=f"diag_task_btn_{task['id']}", use_container_width=True, disabled=not can_diagnose):
                        trigger_confirm(f"diag_task_{task['id']}")

                    # 任务级诊断确认对话框
                    cfm = confirm_dialog(
                        f"diag_task_{task['id']}",
                        "诊断本任务",
                        f"将对任务「{task['task_name']}」下的 {work_count} 条作品执行诊断。确定继续吗？",
                        confirm_label="开始诊断"
                    )
                    if cfm is True:
                        st.session_state[f'diag_triggered_{task["id"]}'] = True

    # ==================== 处理任务级诊断请求 ====================
    triggered_task_ids = [tid for tid in [t['id'] for t in filtered_tasks]
                          if st.session_state.get(f'diag_triggered_{tid}', False)]
    for tid in triggered_task_ids:
        st.session_state[f'diag_triggered_{tid}'] = False
        task = next((t for t in filtered_tasks if t['id'] == tid), None)
        if task:
            acc = next((a for a in accounts if a['id'] == task['account_id']), None)
            platform = acc['platform'] if acc else 'douyin'
            task_works = _cached_works_by_task(tid)
            works_with_data = [w for w in task_works if w.get('raw_data') and w['raw_data'] != {}]

            if not works_with_data:
                st.warning(f"任务「{task['task_name']}」下没有已录入数据的作品，无法诊断")
                continue

            status = st.status(f"🚀 开始诊断 - {task['task_name']}", expanded=True)
            status.write(f"📋 准备诊断 {len(works_with_data)} 条作品 | 模式: {diag_mode}")

            try:
                status.update(label=f"🔍 诊断中 - {task['task_name']}", state="running", expanded=True)

                if diag_mode == "📋 规则诊断":
                    results = run_batch_diagnosis(diag_start, task_id=tid)
                    status.write(f"✅ 规则诊断完成，共处理 {len(results)} 条作品")
                else:
                    diag_query = f"{task['task_name']} {task.get('content_type_name', '')}"
                    knowledge_context = _build_rag_knowledge_context(platform, diag_query, ai_service)
                    ai_results = []
                    progress = status.progress(0)
                    for i, work in enumerate(works_with_data):
                        result = ai_service.diagnose_single(
                            platform=platform,
                            work_data=work['raw_data'],
                            work_title=work['work_title'],
                            task_info={
                                'task_name': task['task_name'],
                                'content_type': task.get('content_type_name', ''),
                                'publish_time': work.get('publish_time', '')
                            },
                            knowledge_context=knowledge_context
                        )
                        work_mgr.update_work_diagnosis(
                            work['id'],
                            signal=result['signal'],
                            conclusion=result['conclusion'],
                            reason=result['reason'],
                            action=result['action'] + f" [评分:{result.get('score', 0)}]"
                        )
                        ai_results.append(result)
                        progress.progress((i + 1) / len(works_with_data), f"诊断中: {i + 1}/{len(works_with_data)}")
                    status.write(f"✅ AI诊断完成，共处理 {len(ai_results)} 条作品")

                status.update(label=f"✅ 诊断完成 - {task['task_name']}", state="complete", expanded=False)
                # 清除该任务的作品缓存，确保下次渲染获取最新诊断数据
                _cached_works_by_task.clear(tid)
                # 使用 toast 提示（持久化，不会因 rerun 丢失）
                st.toast(f"✅ 任务「{task['task_name']}」诊断完成！共处理 {len(works_with_data)} 条作品", icon="✅")
                # 保存成功标记，rerun 后显示在页面顶部
                st.session_state[f'diag_success_{tid}'] = f"✅ 任务「{task['task_name']}」诊断完成！共处理 {len(works_with_data)} 条作品"
                st.rerun()
            except Exception as e:
                status.update(label=f"❌ 诊断失败 - {task['task_name']}", state="error", expanded=True)
                status.write(f"错误信息: {str(e)}")
                st.error(f"任务「{task['task_name']}」诊断失败: {str(e)}")

    # ==================== 处理单作品重新诊断请求 ====================
    rediag_work_ids = [wid for wid in [w['id'] for t in filtered_tasks for w in _cached_works_by_task(t['id'])]
                      if st.session_state.get(f'rediag_triggered_{wid}', False)]
    for wid in rediag_work_ids:
        st.session_state[f'rediag_triggered_{wid}'] = False
        work_item = None
        for t in filtered_tasks:
            for w in _cached_works_by_task(t['id']):
                if w['id'] == wid:
                    work_item = w
                    break
            if work_item:
                break

        if work_item and work_item.get('raw_data') and work_item['raw_data'] != {}:
            task_item = next((t for t in filtered_tasks if t['id'] == work_item['task_id']), None)
            acc = next((a for a in accounts if a['id'] == task_item['account_id']), None) if task_item else None
            platform = acc['platform'] if acc else 'douyin'

            work_title = work_item['work_title']
            status = st.status(f"🚀 开始诊断 - {work_title}", expanded=True)
            status.write(f"📋 准备诊断 1 条作品 | 模式: {diag_mode}")

            try:
                status.update(label=f"🔍 诊断中 - {work_title}", state="running", expanded=True)

                if diag_mode == "📋 规则诊断":
                    results = run_batch_diagnosis(diag_start)
                    matched = [r for r in results if r.get('work_id') == wid]
                    if matched:
                        m = matched[0]
                        work_mgr.update_work_diagnosis(
                            wid, signal=m.get('signal', ''), conclusion=m.get('conclusion', ''),
                            reason=m.get('reason', ''), action=m.get('action', '')
                        )
                        status.write(f"✅ 规则诊断完成，信号灯: {m.get('signal', '未知')}")
                    else:
                        status.write("⚠️ 规则诊断已完成，但未找到该作品的诊断结果")
                else:
                    diag_query = f"{work_title} {task_item['task_name'] if task_item else ''} {task_item.get('content_type_name', '') if task_item else ''}"
                    knowledge_context = _build_rag_knowledge_context(platform, diag_query, ai_service)
                    result = ai_service.diagnose_single(
                        platform=platform,
                        work_data=work_item['raw_data'],
                        work_title=work_title,
                        task_info={
                            'task_name': task_item['task_name'] if task_item else '',
                            'content_type': task_item.get('content_type_name', '') if task_item else '',
                            'publish_time': work_item.get('publish_time', '')
                        },
                        knowledge_context=knowledge_context
                    )
                    work_mgr.update_work_diagnosis(
                        wid,
                        signal=result['signal'],
                        conclusion=result['conclusion'],
                        reason=result['reason'],
                        action=result['action'] + f" [评分:{result.get('score', 0)}]"
                    )
                    status.write(f"✅ AI诊断完成 | 评分: {result.get('score', 0)} | 信号灯: {result['signal']}")

                status.update(label=f"✅ 诊断完成 - {work_title}", state="complete", expanded=False)
                # 清除该作品所属任务的缓存
                if task_item:
                    _cached_works_by_task.clear(task_item['id'])
                st.toast(f"✅ 作品「{work_title}」诊断完成！", icon="✅")
                st.session_state[f'diag_success_{wid}'] = f"✅ 作品「{work_title}」诊断完成！"
                st.rerun()
            except Exception as e:
                status.update(label=f"❌ 诊断失败 - {work_title}", state="error", expanded=True)
                status.write(f"错误信息: {str(e)}")
                st.error(f"作品「{work_title}」诊断失败: {str(e)}")

    st.markdown("---")

    # ==================== 诊断操作区 - 使用 action-row 确保响应式布局 ====================
    st.html('<div class="action-row">')
    diag_col1, diag_col2, diag_col3 = st.columns([1, 1, 2])
    with diag_col1:
        if st.button("🚀 执行全量诊断", type="primary", use_container_width=True):
            trigger_confirm("full_diag")

    # 全量诊断确认对话框
    task_count = len(tasks)
    diag_cfm = confirm_dialog(
        "full_diag",
        "执行全量诊断",
        f"将对 {task_count} 个任务下的所有作品执行{diag_mode}，可能需要一定时间。确定继续吗？",
        confirm_label="开始诊断"
    )
    if diag_cfm is True:
        if diag_mode == "🤖 AI诊断" and not ai_configured:
            st.error("AI未配置，无法执行AI诊断")
        else:
            status = st.status(f"🚀 开始诊断 - 全量 ({task_count}个任务)", expanded=True)
            status.write(f"📋 准备对 {task_count} 个任务执行{diag_mode}")

            try:
                status.update(label="🔍 诊断中 - 全量", state="running", expanded=True)

                if diag_mode == "📋 规则诊断":
                    results = run_batch_diagnosis(diag_start)
                    status.write(f"✅ 规则诊断完成，共处理 {len(results)} 条作品")
                    status.update(label="✅ 诊断完成 - 全量", state="complete", expanded=False)
                    # 清除所有任务的作品缓存
                    for t in tasks:
                        _cached_works_by_task.clear(t['id'])
                    st.toast(f"✅ 全量规则诊断完成！共诊断 {len(results)} 条作品", icon="✅")
                    st.rerun()
                else:
                    works_data = []
                    for task in tasks:
                        acc = next((a for a in accounts if a['id'] == task['account_id']), None)
                        platform = acc['platform'] if acc else 'douyin'
                        works = _cached_works_by_task(task['id'])
                        diag_query = f"{task['task_name']} {task.get('content_type_name', '')}"
                        knowledge_context = _build_rag_knowledge_context(platform, diag_query, ai_service)
                        for work in works:
                            if work['raw_data']:
                                works_data.append({
                                    'platform': platform,
                                    'work_data': work['raw_data'],
                                    'work_title': work['work_title'],
                                    'work_id': work['id'],
                                    'task_info': {
                                        'task_name': task['task_name'],
                                        'content_type': task.get('content_type_name', ''),
                                        'publish_time': work.get('publish_time', '')
                                    },
                                    'knowledge_context': knowledge_context
                                })

                    if not works_data:
                        status.write("⚠️ 没有可诊断的作品数据")
                        status.update(label="⚠️ 无数据 - 全量", state="error", expanded=True)
                    else:
                        progress = status.progress(0)
                        ai_results = []
                        for i, wd in enumerate(works_data):
                            result = ai_service.diagnose_single(
                                platform=wd['platform'],
                                work_data=wd['work_data'],
                                task_info=wd.get('task_info'),
                                knowledge_context=wd.get('knowledge_context', '')
                            )
                            work_mgr.update_work_diagnosis(
                                wd['work_id'],
                                signal=result['signal'],
                                conclusion=result['conclusion'],
                                reason=result['reason'],
                                action=result['action'] + f" [评分:{result.get('score', 0)}]"
                            )
                            ai_results.append(result)
                            progress.progress((i + 1) / len(works_data), f"诊断中: {i + 1}/{len(works_data)}")

                        total_latency = sum(r.get('_latency', 0) for r in ai_results)
                        status.write(f"✅ AI诊断完成，共处理 {len(ai_results)} 条作品 | 总耗时: {total_latency:.1f}s")
                        status.update(label=f"✅ 诊断完成 - 全量 ({len(ai_results)}条)", state="complete", expanded=False)
                        # 清除所有任务的作品缓存
                        for t in tasks:
                            _cached_works_by_task.clear(t['id'])
                        st.toast(f"✅ 全量AI诊断完成！共诊断 {len(ai_results)} 条作品", icon="✅")
                        st.rerun()
            except Exception as e:
                status.update(label="❌ 诊断失败 - 全量", state="error", expanded=True)
                status.write(f"错误信息: {str(e)}")
                st.error(f"诊断失败: {str(e)}")

    # 诊断成功提示（rerun 后显示）
    diag_success_keys = [k for k in list(st.session_state.keys()) if k.startswith('diag_success_')]
    for sk in diag_success_keys:
        msg = st.session_state.pop(sk)
        st.success(msg)

    with diag_col2:
        if st.button("🔄 刷新数据", use_container_width=True):
            trigger_confirm("diag_refresh")

    # 刷新确认对话框（诊断页面）
    cfm = confirm_dialog(
        "diag_refresh",
        "刷新诊断数据",
        "确定要刷新诊断数据吗？当前页面的诊断结果将被重新加载。",
        confirm_label="刷新"
    )
    if cfm is True:
        st.rerun()
    st.html('</div>')

    # 已诊断作品展示
    st.markdown("---")
    st.markdown("### 📊 诊断报告")

    # 重新获取诊断后的数据
    all_results = []
    for task in tasks:
        acc = next((a for a in accounts if a['id'] == task['account_id']), None)
        platform = acc['platform'] if acc else 'douyin'
        works = _cached_works_by_task(task['id'])

        for work in works:
            if work['diagnosis_signal']:
                all_results.append({
                    'task_name': task['task_name'],
                    'account': acc['account_name'] if acc else '未知',
                    'platform': platform,
                    'work_title': work['work_title'],
                    'publish_time': work.get('publish_time') or '未设置',
                    'signal': work['diagnosis_signal'],
                    'conclusion': work['diagnosis_conclusion'],
                    'reason': work['diagnosis_reason'],
                    'action': work['diagnosis_action'],
                    'raw_data': work['raw_data'],
                    'diagnosed_at': work.get('diagnosed_at', '')
                })

    if not all_results:
        st.info("尚未执行诊断，请点击上方'执行全量诊断'按钮")
        return

    # 信号灯统计
    signal_stats = {'green': 0, 'yellow': 0, 'red': 0}
    for r in all_results:
        signal_stats[r['signal']] = signal_stats.get(r['signal'], 0) + 1

    sc1, sc2, sc3, sc4 = st.columns(4)
    sc1.markdown(f'<div class="stat-card stat-card-purple"><h3>📋 诊断总数</h3><h2>{len(all_results)}</h2></div>', unsafe_allow_html=True)
    sc2.markdown(f'<div class="stat-card stat-card-green"><h3>🟢 绿灯</h3><h2>{signal_stats["green"]}</h2></div>', unsafe_allow_html=True)
    sc3.markdown(f'<div class="stat-card stat-card-pink"><h3>🟡 黄灯</h3><h2>{signal_stats["yellow"]}</h2></div>', unsafe_allow_html=True)
    sc4.markdown(f'<div class="stat-card stat-card-gray"><h3>🔴 红灯</h3><h2>{signal_stats["red"]}</h2></div>', unsafe_allow_html=True)

    # 平均评分（AI诊断时）
    if diag_mode == "🤖 AI诊断":
        scores = []
        for r in all_results:
            if r['action'] and '评分:' in r['action']:
                try:
                    score = int(r['action'].split('评分:')[1].replace(']', '').strip())
                    scores.append(score)
                except:
                    pass
        if scores:
            avg_score = sum(scores) / len(scores)
            st.markdown(f"### 📈 AI平均评分: **{avg_score:.1f}** 分")

    # 按信号灯分组展示详情
    for signal_key, signal_name in [('green', '🟢 绿灯作品'), ('yellow', '🟡 黄灯作品'), ('red', '🔴 红灯作品')]:
        group = [r for r in all_results if r['signal'] == signal_key]
        if not group:
            continue

        st.markdown(f"---")
        st.markdown(f"### {signal_name} ({len(group)}条)")

        for r in group:
            sig_color = SIGNAL_COLORS.get(r['signal'], '#95a5a6')
            sig_label = SIGNAL_LABELS.get(r['signal'], r['signal'])

            with st.expander(f"📌 {r['work_title']} | {r['account']} | {r['task_name']}"):
                platform_name = get_all_platforms().get(r['platform'], r['platform'])

                # 基础信息：平台 | 发布时间 | 诊断时间（同类信息放一行，间隔明显，自动换行）
                meta_items = [
                    f"<span><strong>平台</strong>: {html_mod.escape(str(platform_name))}</span>",
                    f"<span style='color:#5f6b7a;'>|</span>",
                    f"<span><strong>发布时间</strong>: {html_mod.escape(str(r['publish_time']))}</span>"
                ]
                if r.get('diagnosed_at'):
                    meta_items += [
                        f"<span style='color:#5f6b7a;'>|</span>",
                        f"<span><strong>诊断时间</strong>: {html_mod.escape(str(r['diagnosed_at']))}</span>"
                    ]
                st.html(
                    f"<div style='display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; "
                    f"margin-bottom:10px; font-size:0.9rem;'>{''.join(meta_items)}</div>"
                )

                # 作品数据：标签式紧凑展示
                if r['raw_data']:
                    metric_tags = []
                    for k, v in r['raw_data'].items():
                        metric_label = next(
                            (m['metric_label'] for m in config_mgr.get_platform_metrics(r['platform']) if m['metric_key'] == k),
                            k
                        )
                        metric_tags.append(
                            f"<span style='background:rgba(52,152,219,0.15); color:#5dade2; "
                            f"padding:2px 8px; border-radius:4px; font-size:0.82rem; white-space:nowrap;'>"
                            f"<strong>{html_mod.escape(str(metric_label))}</strong>: {html_mod.escape(str(v))}</span>"
                        )
                    st.html(
                        f"<div style='display:flex; flex-wrap:wrap; gap:8px; align-items:center; "
                        f"margin-bottom:12px;'>"
                        f"<strong style='font-size:0.9rem; white-space:nowrap;'>📊 作品数据</strong>"
                        f"{''.join(metric_tags)}</div>"
                    )

                # 诊断结果、结论、原因、建议动作（同类信息紧凑排列）
                action_label = "🤖 AI建议动作" if (diag_mode == "🤖 AI诊断" and r['action']) else "建议动作"
                action_text = html_mod.escape(str(r['action'])) if r['action'] else "—"

                st.html(f"""
                <div style="display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin-bottom:8px; font-size:0.9rem;">
                    <span><strong>诊断结果</strong>: <span class="status-badge" style="background-color: {sig_color};">{sig_label}</span></span>
                    <span style="color:#5f6b7a;">|</span>
                    <span><strong>结论</strong>: {html_mod.escape(str(r['conclusion']))}</span>
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin-bottom:8px; font-size:0.9rem;">
                    <span><strong>原因</strong>: {html_mod.escape(str(r['reason']))}</span>
                    <span style="color:#5f6b7a;">|</span>
                    <span><strong>{action_label}</strong>: {action_text}</span>
                </div>
                """)

                # 建议动作列表：标签式紧凑展示
                actions = SIGNAL_ACTIONS.get(r['signal'], [])
                if actions:
                    action_tags = "".join([
                        f"<span style='background:rgba(39,174,96,0.15); color:#58d68d; "
                        f"padding:2px 8px; border-radius:4px; font-size:0.82rem; white-space:nowrap;'>"
                        f"• {html_mod.escape(str(act))}</span>"
                        for act in actions
                    ])
                    st.html(
                        f"<div style='display:flex; flex-wrap:wrap; gap:8px; align-items:center; "
                        f"margin-bottom:4px;'>"
                        f"<strong style='font-size:0.9rem; white-space:nowrap;'>💡 建议动作</strong>"
                        f"{action_tags}</div>"
                    )


# ==================== 页面：知识库 ====================

def render_knowledge_page():
    st.markdown('<h1 class="main-header">📚 知识库</h1>', unsafe_allow_html=True)
    ai_service = get_ai_service()

    # 统计概览
    stats = knowledge_mgr.get_statistics()
    doc_stats = doc_mgr.get_statistics()
    doc_size_mb = doc_stats["total_size"] / 1024 / 1024
    learned = ai_service.get_learned_context() if ai_service.is_configured() else ''

    # 计算已学习的知识/文档数量（自动初始化旧系统记录）
    if ai_service.is_configured():
        learned_records = ai_service._ensure_learning_records()
    else:
        learned_records = {'knowledge': {}, 'documents': {}}
    learned_kb_count = len(learned_records.get('knowledge', {}))
    learned_doc_count = len(learned_records.get('documents', {}))
    learned_total = learned_kb_count + learned_doc_count

    stats_html = f'''
    <div style="display:flex;gap:6px 14px;margin-bottom:16px;flex-wrap:wrap;">
        <div class="stat-card stat-card-purple" style="flex:1;min-width:120px;"><h3>📚 知识条目</h3><h2>{stats["total"]}</h2></div>
        <div class="stat-card stat-card-blue" style="flex:1;min-width:120px;"><h3>📄 文档</h3><h2>{doc_stats["total"]}</h2></div>
        <div class="stat-card stat-card-green" style="flex:1;min-width:120px;"><h3>🧠 AI已学习</h3><h2>{"✅ " + str(learned_total) + " 项" if learned_total > 0 else "❌ 未学习"}</h2></div>
        <div class="stat-card stat-card-gray" style="flex:1;min-width:120px;"><h3>🗂️ 分类数</h3><h2>{len(knowledge_mgr.get_categories())}</h2></div>
    </div>
    '''
    st.html(stats_html)

    # RAG 语义索引状态与重建
    with st.expander("🔎 语义索引（RAG）", expanded=False):
        try:
            from rag_service import get_rag_service
            rag = get_rag_service()
            rag_stats = rag.get_index_stats()
            rcol1, rcol2, rcol3 = st.columns(3)
            rcol1.metric("索引片段", rag_stats['total'])
            rcol2.metric("已向量化", rag_stats['embedded'])
            rcol3.metric("待向量化", rag_stats['pending'])
            st.caption(f"来源分布: {rag_stats.get('by_source')}")
            if st.button("🔄 重建语义索引", key="rebuild_rag_index"):
                with st.spinner("正在重建语义索引..."):
                    result = rag.reindex_all()
                st.success(f"重建完成：{result.get('chunks', 0)} 个片段，向量化 {result.get('embedded', 0)} 个")
                st.rerun()
        except Exception as e:
            st.caption(f"RAG 索引不可用: {e}")

    # 四个标签页
    tab_kb, tab_doc, tab_ai, tab_cat, tab_tag = st.tabs([
        "📖 知识条目", "📂 文档管理", "🧠 AI学习", "🗂️ 分类管理", "🏷️ 标签管理"
    ])

    # ==================== Tab1: 知识条目 ====================
    with tab_kb:
        # 新建知识（弹窗模式）
        nk_col, _nk_sp = st.columns([1, 3])
        with nk_col:
            if st.button("➕ 新增知识", key="open_new_kb_modal", type="primary"):
                new_knowledge_modal()

        # 筛选和搜索
        col1, col2, col3, col4 = st.columns([1, 1, 1, 1])
        with col1:
            filter_cat = st.selectbox("按分类筛选", [""] + knowledge_mgr.get_categories(),
                                       format_func=lambda x: "全部分类" if not x else x,
                                       key="kb_filter_cat")
        with col2:
            filter_platform = st.selectbox("按平台筛选", [""] + list(get_all_platforms().keys()),
                                            format_func=lambda x: "全部平台" if not x else get_all_platforms().get(x, x),
                                            key="kb_filter_plat")
        with col3:
            filter_enabled = st.selectbox("按启用状态", ["all", "enabled", "disabled"],
                                           format_func=lambda x: {"all": "全部", "enabled": "✅ 已启用", "disabled": "⛔ 未启用"}.get(x, x),
                                           key="kb_filter_enabled")
        with col4:
            search_kw = st.text_input("🔍 搜索知识库", placeholder="输入关键词...", key="kb_search_kw")

        enabled_param = None
        if filter_enabled == "enabled":
            enabled_param = 1
        elif filter_enabled == "disabled":
            enabled_param = 0

        knowledge_list = _cached_knowledge(
            platform=filter_platform or None,
            is_enabled=enabled_param
        )
        if search_kw:
            knowledge_list = knowledge_mgr.search_knowledge(search_kw, platform=filter_platform, is_enabled=enabled_param)

        if not knowledge_list:
            st.info("暂无知识条目")
        else:
            for item in knowledge_list:
                status_icon = "✅" if item.get('is_enabled', 1) else "⛔"
                priority_icon = '⭐' if item['priority'] >= 2 else '📌'

                with st.container():
                    with st.expander(f"{priority_icon} {status_icon} [{item['category']}] {item['title']} ({get_all_platforms().get(item['platform'], '全部')})"):
                        content_html = f'<div style="padding:8px 0;"><strong>内容</strong>: {html_mod.escape(str(item["content"]))}</div>'
                        st.html(content_html)

                        c1, c2 = st.columns([1, 1])
                        with c1:
                            if st.button("✏️ 编辑", key=f"edit_kb_{item['id']}"):
                                edit_knowledge_modal(item)
                        with c2:
                            if st.button("🗑️ 删除", key=f"del_kb_{item['id']}"):
                                trigger_confirm(f"del_kb_{item['id']}")

                        cfm = confirm_dialog(
                            f"del_kb_{item['id']}",
                            "删除知识条目",
                            f"确定要删除知识条目「{item['title']}」吗？此操作不可撤销。",
                            confirm_label="删除", danger=True
                        )
                        if cfm is True:
                            knowledge_mgr.delete_knowledge(item['id'])
                            st.success("已删除")
                            st.cache_data.clear()
                            st.rerun()

    # ==================== Tab2: 文档管理 ====================
    with tab_doc:
        # 上传文档（弹窗模式）
        up_col, _up_sp = st.columns([1, 3])
        with up_col:
            if st.button("📤 上传新文档", key="open_upload_doc_modal", type="primary"):
                upload_document_modal()

        # 文档列表
        st.markdown("##### 📋 文档列表")
        fcol1, fcol2, fcol3 = st.columns([1, 1, 1])
        with fcol1:
            doc_cats = knowledge_mgr.get_categories()
            doc_filter_cat = st.selectbox("按分类筛选", [""] + (doc_cats if doc_cats else ["其他"]),
                                          format_func=lambda x: "全部分类" if not x else x,
                                          key="doc_filter_cat")
        with fcol2:
            doc_filter_plat = st.selectbox("按平台筛选", [""] + list(get_all_platforms().keys()),
                                           format_func=lambda x: "全部平台" if not x else get_all_platforms().get(x, x),
                                           key="doc_filter_plat")
        with fcol3:
            all_tags = doc_mgr.get_all_tags()
            doc_filter_tag = st.selectbox("按标签筛选", [""] + all_tags,
                                          format_func=lambda x: "全部标签" if not x else f"#{x}",
                                          key="doc_filter_tag")

        docs = doc_mgr.get_all_documents(
            category=doc_filter_cat or None,
            platform=doc_filter_plat or None,
            tag=doc_filter_tag or None
        )

        if not docs:
            st.info("暂无文档，请先上传")
        else:
            for doc in docs:
                ext_icon = {'📄': '.txt', '📕': '.pdf', '📘': '.doc', '📗': '.docx',
                            '📊': '.xls', '📈': '.xlsx', '📝': '.md', '📋': '.csv'}
                icon = next((k for k, v in ext_icon.items() if doc['file_ext'] == v), '📄')
                tags_display = ""
                if doc.get('tags'):
                    tag_list = _split_tags(doc['tags'])
                    tags_display = " | " + " ".join([f"`{t}`" for t in tag_list])

                with st.expander(f"{icon} {doc['file_name']} ({doc['file_size']/1024:.1f}KB) - {doc['category']}{tags_display}"):
                    st.markdown(f"**分类**: {doc['category']} | **平台**: {get_all_platforms().get(doc['platform'], '全部')}")
                    st.markdown(f"**上传时间**: {doc['created_at']} | **状态**: {doc['upload_status']}")
                    if doc['description']:
                        st.markdown(f"**描述**: {doc['description']}")
                    if doc.get('tags'):
                        tag_list = _split_tags(doc['tags'])
                        st.markdown(f"**标签**: {' '.join([f'`{t}`' for t in tag_list])}")

                    if st.button("👁️ 预览内容", key=f"preview_doc_{doc['id']}"):
                        with st.spinner("正在解析文档..."):
                            preview = doc_mgr.get_file_preview(doc['id'])
                            st.text_area("文档预览", value=preview, height=200, disabled=True)

                    dc1, dc2, dc3 = st.columns([1, 1, 1])
                    with dc1:
                        with open(doc['file_path'], 'rb') as f:
                            st.download_button(
                                "⬇️ 下载原文件",
                                data=f.read(),
                                file_name=doc['file_name'],
                                key=f"download_doc_{doc['id']}"
                            )
                    with dc2:
                        if st.button("✏️ 编辑标签", key=f"edit_doc_tags_{doc['id']}"):
                            edit_document_modal(doc)
                    with dc3:
                        if st.button("🗑️ 删除", key=f"del_doc_{doc['id']}"):
                            trigger_confirm(f"del_doc_{doc['id']}")

                    cfm = confirm_dialog(
                        f"del_doc_{doc['id']}",
                        "删除文档",
                        f"确定要删除文档「{doc['file_name']}」吗？此操作不可撤销。",
                        confirm_label="删除", danger=True
                    )
                    if cfm is True:
                        doc_mgr.delete_document(doc['id'])
                        st.success("文档已删除")
                        st.rerun()

    # ==================== Tab3: AI学习 ====================
    with tab_ai:
        if not ai_service.is_configured():
            st.warning("⚠️ AI服务未配置，请先在'总配置'页面设置API Key")
        else:
            st.markdown(f"✅ AI已配置 | 模型: {ai_service.config['model_name']}")

            # 后台任务状态区：fragment 每5秒自动局部刷新
            # （旧实现为 while+sleep 阻塞轮询 + 反复更新 placeholder HTML，
            #  在 st.tabs 内会引发 react-dom removeChild 前端崩溃，已移除）
            _render_ai_task_status()

            # 显示已学习的知识摘要
            learned = ai_service.get_learned_context()
            if learned:
                with st.expander("📖 当前AI已学习知识摘要", expanded=False):
                    st.text_area("知识摘要", value=learned, height=200, disabled=True,
                                 key="learned_context_display")
                    col_clr1, col_clr2 = st.columns([1, 3])
                    with col_clr1:
                        if st.button("🗑️ 清除已学习内容", key="clear_learned"):
                            trigger_confirm("clear_learned")
                    cfm = confirm_dialog(
                        "clear_learned",
                        "清除AI已学习内容",
                        "确定要清除AI已学习的知识摘要和学习记录吗？清除后AI诊断将不再包含该摘要。",
                        confirm_label="清除", danger=True
                    )
                    if cfm is True:
                        conn = get_connection()
                        cursor = conn.cursor()
                        cursor.execute("DELETE FROM global_config WHERE config_key = 'learned_knowledge_context'")
                        cursor.execute("DELETE FROM global_config WHERE config_key = 'ai_learned_records'")
                        conn.commit()
                        conn.close()
                        st.success("已清除AI学习内容和学习记录")
                        st.rerun()
            else:
                st.info("💡 AI尚未学习任何知识。请选择下方知识条目和文档，点击「让AI学习」按钮。")

            st.markdown("---")

            # 选择知识条目
            st.markdown("##### 📖 选择知识条目")
            all_knowledge = knowledge_mgr.get_all_knowledge(is_enabled=1)

            if not all_knowledge:
                st.info("暂无可选知识条目")
            else:
                # 获取学习状态
                kb_status = ai_service.get_all_learned_status(all_knowledge)

                # 统计已学习数量
                learned_count = sum(1 for s in kb_status['knowledge'].values() if s.get('learned'))
                changed_count = sum(1 for s in kb_status['knowledge'].values() if s.get('changed'))
                if learned_count > 0:
                    status_parts = [f"✅ 已学习 {learned_count} 项"]
                    if changed_count > 0:
                        status_parts.append(f"🔄 已变更需重学 {changed_count} 项")
                    st.caption(" | ".join(status_parts))

                # ---------- 筛选与批量操作栏 ----------
                all_platforms = get_all_platforms()
                
                # 计算当前已选中数量
                kb_sel_count = sum(1 for item in all_knowledge 
                                  if st.session_state.get(f"learn_kb_{item['id']}", False))
                
                fb_col1, fb_col2, fb_col3, fb_col4, fb_col5 = st.columns([3, 1, 1, 1, 1])
                with fb_col1:
                    kb_search = st.text_input("🔍 搜索标题", key="ai_kb_search_filter", placeholder="输入关键词筛选...").strip()
                with fb_col2:
                    kb_filter_plat = st.selectbox("平台", [""] + list(all_platforms.keys()), 
                                                   format_func=lambda x: "全部平台" if not x else all_platforms.get(x, x),
                                                   key="ai_kb_filter_plat")
                with fb_col3:
                    if st.button("☑️ 全选", key="ai_kb_select_all", use_container_width=True):
                        for item in all_knowledge:
                            st.session_state[f"learn_kb_{item['id']}"] = True
                        st.rerun()
                with fb_col4:
                    if st.button("🔄 选变更", key="ai_kb_select_changed", use_container_width=True):
                        for item in all_knowledge:
                            status = kb_status['knowledge'].get(str(item['id']), {})
                            st.session_state[f"learn_kb_{item['id']}"] = bool(status.get('changed'))
                        st.rerun()
                with fb_col5:
                    if st.button("🧹 清空", key="ai_kb_clear_sel", use_container_width=True):
                        for item in all_knowledge:
                            st.session_state[f"learn_kb_{item['id']}"] = False
                        st.rerun()

                # 筛选后的知识列表
                filtered_kb = all_knowledge
                if kb_search:
                    filtered_kb = [item for item in filtered_kb if kb_search.lower() in item['title'].lower()]
                if kb_filter_plat:
                    filtered_kb = [item for item in filtered_kb if item['platform'] == kb_filter_plat]

                # 显示筛选结果统计
                sel_now = sum(1 for item in filtered_kb 
                              if st.session_state.get(f"learn_kb_{item['id']}", False))
                st.caption(f"共 {len(all_knowledge)} 条，筛选 {len(filtered_kb)} 条，已选中 {sel_now} 条")
                st.markdown("---")

                # 按分类分组显示筛选后的条目
                cat_groups = {}
                for item in filtered_kb:
                    cat = item['category']
                    if cat not in cat_groups:
                        cat_groups[cat] = []
                    cat_groups[cat].append(item)

                selected_knowledge = []
                for cat, items in cat_groups.items():
                    sel_in_cat = sum(1 for item in items 
                                     if st.session_state.get(f"learn_kb_{item['id']}", False))
                    with st.expander(f"📁 {cat} ({len(items)} 条, 已选 {sel_in_cat})", expanded=False):
                        ex_col1, ex_col2 = st.columns([1, 4])
                        with ex_col1:
                            if st.button(f"☑️ 全选此分类", key=f"select_all_{cat}"):
                                for item in items:
                                    st.session_state[f"learn_kb_{item['id']}"] = True
                                st.rerun()
                        with ex_col2:
                            if st.button(f"🧹 清空此分类", key=f"clear_{cat}"):
                                for item in items:
                                    st.session_state[f"learn_kb_{item['id']}"] = False
                                st.rerun()
                        for item in items:
                            status = kb_status['knowledge'].get(str(item['id']), {})
                            status_icon = ""
                            if status.get('learned'):
                                if status.get('changed'):
                                    status_icon = " 🔄"
                                else:
                                    status_icon = " ✅"
                            label = f"{status_icon} {item['title']} ({all_platforms.get(item['platform'], '全部')})"
                            checked = st.checkbox(
                                label,
                                key=f"learn_kb_{item['id']}",
                                value=st.session_state.get(f"learn_kb_{item['id']}", False)
                            )
                            if checked:
                                selected_knowledge.append(item)

            # 选择文档
            st.markdown("##### 📂 选择文档（可选）")
            all_docs = doc_mgr.get_all_documents()

            selected_docs = []

            if not all_docs:
                st.info("暂无可选文档")
            else:
                # 预加载所有文档的学习状态
                doc_previews_temp = []
                for doc in all_docs:
                    doc_previews_temp.append({
                        'id': doc['id'],
                        'file_name': doc['file_name'],
                        'preview': doc_mgr.get_file_preview(doc['id'])
                    })
                doc_status = ai_service.get_all_learned_status([], doc_previews_temp)
                doc_status_map = doc_status.get('documents', {})

                doc_learned = sum(1 for s in doc_status_map.values() if s.get('learned'))
                doc_changed = sum(1 for s in doc_status_map.values() if s.get('changed'))
                if doc_learned > 0:
                    parts = [f"✅ 已学习 {doc_learned} 项"]
                    if doc_changed > 0:
                        parts.append(f"🔄 已变更需重学 {doc_changed} 项")
                    st.caption(" | ".join(parts))

                # ---------- 文档筛选与批量操作栏 ----------
                doc_categories = sorted(set(doc.get('category', '') for doc in all_docs if doc.get('category')))
                doc_platforms = sorted(set(doc.get('platform', '') for doc in all_docs if doc.get('platform')))
                
                dfb_col1, dfb_col2, dfb_col3, dfb_col4, dfb_col5 = st.columns([3, 1, 1, 1, 1])
                with dfb_col1:
                    doc_search = st.text_input("🔍 搜索文件名", key="ai_doc_search_filter", placeholder="输入关键词筛选...").strip()
                with dfb_col2:
                    doc_filter_cat = st.selectbox("分类", [""] + doc_categories, key="ai_doc_filter_cat")
                with dfb_col3:
                    doc_filter_plat = st.selectbox("平台", [""] + doc_platforms, key="ai_doc_filter_plat")
                with dfb_col4:
                    if st.button("☑️ 全选", key="ai_doc_select_all", use_container_width=True):
                        for doc in all_docs:
                            st.session_state[f"learn_doc_{doc['id']}"] = True
                        st.rerun()
                with dfb_col5:
                    if st.button("🧹 清空", key="ai_doc_clear_sel", use_container_width=True):
                        for doc in all_docs:
                            st.session_state[f"learn_doc_{doc['id']}"] = False
                        st.rerun()

                # 筛选文档
                filtered_docs = all_docs
                if doc_search:
                    filtered_docs = [d for d in filtered_docs if doc_search.lower() in d['file_name'].lower()]
                if doc_filter_cat:
                    filtered_docs = [d for d in filtered_docs if d.get('category') == doc_filter_cat]
                if doc_filter_plat:
                    filtered_docs = [d for d in filtered_docs if d.get('platform') == doc_filter_plat]

                # 显示筛选结果统计
                doc_sel_now = sum(1 for d in filtered_docs 
                                  if st.session_state.get(f"learn_doc_{d['id']}", False))
                st.caption(f"共 {len(all_docs)} 个，筛选 {len(filtered_docs)} 个，已选中 {doc_sel_now} 个")
                st.markdown("---")

                for doc in filtered_docs:
                    tag_info = ""
                    if doc.get('tags'):
                        tag_list = _split_tags(doc['tags'])
                        if tag_list:
                            tag_info = " " + " ".join([f"`{t}`" for t in tag_list])
                    status = doc_status_map.get(str(doc['id']), {})
                    status_icon = ""
                    if status.get('learned'):
                        if status.get('changed'):
                            status_icon = " 🔄"
                        else:
                            status_icon = " ✅"
                    label = f"{status_icon} {doc['file_name']} ({doc['file_size']/1024:.1f}KB) - {doc.get('category', '')}{tag_info}"
                    checked = st.checkbox(
                        label,
                        key=f"learn_doc_{doc['id']}",
                        value=st.session_state.get(f"learn_doc_{doc['id']}", False)
                    )
                    if checked:
                        preview = doc_mgr.get_file_preview(doc['id'])
                        selected_docs.append({
                            'id': doc['id'],
                            'file_name': doc['file_name'],
                            'preview': preview
                        })

            # 学习按钮（异步后台执行）
            st.markdown("---")
            total_selected = len(selected_knowledge) + len(selected_docs)
            col_learn1, col_learn2 = st.columns([1, 3])
            with col_learn1:
                if st.button(f"🧠 让AI学习 ({total_selected} 项)", type="primary", disabled=total_selected == 0):
                    with st.spinner("启动学习..."):
                        task_id = ai_service.start_background_learn(selected_knowledge, selected_docs)
                        st.success(f"✅ 已启动任务，AI学习中...")
                        st.rerun()
            with col_learn2:
                st.caption("🔄 学习过程在后台运行，不影响你的其他操作")

    # ==================== Tab4: 分类管理 ====================
    with tab_cat:
        st.markdown("##### 🗂️ 知识分类管理")

        # 新增分类（弹窗模式）
        ncat_col, _ncat_sp = st.columns([1, 3])
        with ncat_col:
            if st.button("➕ 新增分类", key="open_new_cat_modal", type="primary"):
                new_category_modal()

        # 分类列表
        cats = knowledge_mgr.get_categories()
        if not cats:
            st.info("暂无分类")
        else:
            for cat_name in cats:
                usage_count = knowledge_mgr.get_category_usage(cat_name)
                with st.container():
                    cc1, cc2, cc3 = st.columns([3, 1, 1])
                    with cc1:
                        st.markdown(f"📁 **{cat_name}**")
                    with cc2:
                        st.caption(f"使用 {usage_count} 次")
                    with cc3:
                        if st.button("🗑️ 删除", key=f"del_cat_{cat_name}"):
                            trigger_confirm(f"del_cat_{cat_name}")

                    cfm = confirm_dialog(
                        f"del_cat_{cat_name}",
                        f"删除分类「{cat_name}」",
                        f"删除分类后，该分类下的 {usage_count} 条知识条目不会删除，但其分类名不再出现在分类列表中。确定删除吗？",
                        confirm_label="删除", danger=True
                    )
                    if cfm is True:
                        knowledge_mgr.delete_category(cat_name)
                        st.success(f"分类「{cat_name}」已删除")
                        st.rerun()

    # ==================== Tab5: 标签管理（文档预设标签池） ====================
    with tab_tag:
        st.markdown("##### 🏷️ 文档预设标签管理")
        st.caption("预设标签在上传/编辑文档时可多选快速选择，同时支持自定义新标签")

        # 顶部操作栏
        tc1, tc2, tc3, _tcsp = st.columns([1, 1, 1, 2])
        with tc1:
            if st.button("➕ 新增预设标签", key="open_new_tag_modal", type="primary", use_container_width=True):
                _new_tag_modal()
        with tc2:
            if st.button("🔄 同步文档已有标签", key="sync_tags_from_docs", use_container_width=True):
                st.session_state['sync_tags_conf'] = True
            cfm_sync = confirm_dialog(
                "sync_tags_conf", "从文档同步标签",
                "将扫描全部文档，把已在文档中使用但未入池的标签自动添加到预设池中，并刷新使用次数统计。",
                confirm_label="同步"
            )
            if cfm_sync is True:
                n = doc_mgr.merge_docs_tags_into_pool()
                st.success(f"✅ 已同步 {n} 个标签入池")
                st.rerun()

        # 标签池列表
        pool = doc_mgr.list_tag_pool(include_from_docs=False)

        if not pool:
            doc_tags_only = doc_mgr.list_tag_pool(include_from_docs=True)
            if doc_tags_only and len(doc_tags_only) > sum(1 for t in doc_tags_only if t['id'] is not None):
                st.info("预设标签池为空，点击「🔄 同步文档已有标签」可自动从现有文档中提取标签入池")
            else:
                st.info("暂无预设标签，点击「➕ 新增预设标签」开始创建")
        else:
            st.markdown(f"共 **{len(pool)}** 个预设标签")
            st.markdown("---")

            # 标签卡片网格
            cols_per_row = 4
            rows = [pool[i:i + cols_per_row] for i in range(0, len(pool), cols_per_row)]
            for row in rows:
                cols = st.columns(cols_per_row)
                for col, t in zip(cols, row):
                    with col:
                        color = t['color'] or '#1565c0'
                        is_from_docs = t['id'] is None
                        badge = "（仅在文档中使用）" if is_from_docs else ""
                        header_html = (
                            f'<div style="padding:10px;border-radius:8px;'
                            f'background:{color}14;border:1px solid {color}30;">'
                            f'<div style="display:flex;align-items:center;gap:8px;">'
                            f'<span style="display:inline-block;width:10px;height:10px;'
                            f'background:{color};border-radius:3px;"></span>'
                            f'<strong style="color:#1e293b;">{t["tag_name"]}</strong>'
                            f'</div>'
                            f'<div style="margin-top:4px;color:#64748b;font-size:0.8em;">'
                            f'使用 {t["usage_count"] or 0} 次 {badge}</div>'
                            f'</div>'
                        )
                        st.html(header_html)

                        b1, b2, b3 = st.columns(3)
                        with b1:
                            if st.button("✏️ 改名", key=f"rename_tag_{t['tag_name']}", use_container_width=True):
                                st.session_state[f'rename_tag_{t["tag_name"]}_opened'] = True
                        with b2:
                            if st.button("🎨 改色", key=f"color_tag_{t['tag_name']}", use_container_width=True):
                                st.session_state[f'color_tag_{t["tag_name"]}_opened'] = True
                        with b3:
                            if st.button("🗑️ 删除", key=f"del_tag_{t['tag_name']}", use_container_width=True):
                                if t['id'] is None:
                                    queue_toast(f"标签「{t['tag_name']}」尚未入池，无需删除")
                                else:
                                    st.session_state[f'delete_tag_{t["tag_name"]}_opened'] = True

                        # 重命名弹窗
                        if st.session_state.get(f'rename_tag_{t["tag_name"]}_opened'):
                            _rename_tag_modal(t)

                        # 改色弹窗
                        if st.session_state.get(f'color_tag_{t["tag_name"]}_opened'):
                            _color_tag_modal(t)

                        # 删除弹窗
                        if st.session_state.get(f'delete_tag_{t["tag_name"]}_opened'):
                            _delete_tag_modal(t)


def _new_tag_modal():
    """新增预设标签弹窗"""
    @st.dialog("➕ 新增预设标签", width="small")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 预设标签会在文档上传/编辑时显示为快速选择项</div>',
                    unsafe_allow_html=True)
        new_name = st.text_input("标签名称 *", key="nt_name", placeholder="例如：爆款、引流、新手")
        color = _color_picker_block('#1565c0', widget_key_prefix="nt_color")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 创建标签", type="primary", use_container_width=True, key="nt_save"):
                if not new_name.strip():
                    st.error("请输入标签名称")
                    return
                tid = doc_mgr.create_tag(new_name.strip(), color=color)
                if tid:
                    queue_toast(f"标签「{new_name.strip()}」创建成功")
                    st.rerun()
                else:
                    st.error(f"标签「{new_name.strip()}」已存在或创建失败")
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="nt_cancel"):
                st.rerun()
    _dialog()


def _rename_tag_modal(tag_dict):
    """重命名预设标签弹窗"""
    @st.dialog(f"✏️ 重命名标签「{tag_dict['tag_name']}」", width="small")
    def _dialog():
        new_name = st.text_input("新名称 *", value=tag_dict['tag_name'], key="rt_name")
        st.caption("改名后，所有引用旧名称的文档标签会同步更新为新名称")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("💾 保存", type="primary", use_container_width=True, key="rt_save"):
                if not new_name.strip() or new_name.strip() == tag_dict['tag_name']:
                    st.session_state[f'rename_tag_{tag_dict["tag_name"]}_opened'] = False
                    st.rerun()
                ok = doc_mgr.rename_tag(tag_dict['id'], new_name.strip())
                if ok:
                    queue_toast(f"标签已重命名为「{new_name.strip()}」")
                else:
                    st.error("重命名失败（名称可能已被其他标签使用）")
                st.session_state[f'rename_tag_{tag_dict["tag_name"]}_opened'] = False
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="rt_cancel"):
                st.session_state[f'rename_tag_{tag_dict["tag_name"]}_opened'] = False
                st.rerun()
    _dialog()


def _color_tag_modal(tag_dict):
    """修改预设标签颜色弹窗"""
    @st.dialog(f"🎨 修改标签颜色「{tag_dict['tag_name']}」", width="small")
    def _dialog():
        cur_color = tag_dict['color'] or '#1565c0'
        color = _color_picker_block(cur_color, widget_key_prefix=f"ct_{tag_dict['id']}")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("💾 保存", type="primary", use_container_width=True, key="ct_save"):
                doc_mgr.update_tag_color(tag_dict['id'], color)
                st.session_state[f'color_tag_{tag_dict["tag_name"]}_opened'] = False
                queue_toast("标签颜色已更新")
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key="ct_cancel"):
                st.session_state[f'color_tag_{tag_dict["tag_name"]}_opened'] = False
                st.rerun()
    _dialog()


def _delete_tag_modal(tag_dict):
    """删除预设标签弹窗（两种删除模式可选）"""
    tag_name = tag_dict['tag_name']
    tag_id = tag_dict['id']

    @st.dialog(f"🗑️ 删除标签「{tag_name}」", width="small")
    def _dialog():
        st.markdown(
            f'<div style="padding:8px 12px;border-radius:6px;background:#fff3cd;'
            f'border:1px solid #ffc107;color:#856404;margin-bottom:8px;">'
            f'⚠️ 确定删除预设标签「<strong>{tag_name}</strong>」吗？</div>',
            unsafe_allow_html=True
        )
        purge_mode = st.radio(
            "请选择删除方式",
            options=[
                "仅删除预设池定义（推荐）",
                "同时从所有文档中彻底清除"
            ],
            index=0,
            key=f"del_tag_purge_{tag_id}",
            help=(
                "仅删除预设池：标签从快速选择列表中移除，但已引用该标签的文档文本保留不变，之后仍可通过自定义输入使用。"
                "\n彻底清除：不仅删除预设池，还会遍历所有文档，把该标签从文档的 tags 字段中移除。"
            )
        )
        purge_from_docs = purge_mode == "同时从所有文档中彻底清除"

        c1, c2 = st.columns(2)
        with c1:
            btn_label = "⚠️ 彻底删除" if purge_from_docs else "🗑️ 删除预设"
            btn_type = "primary" if purge_from_docs else "secondary"
            if st.button(btn_label, type=btn_type, use_container_width=True,
                         key=f"del_tag_confirm_{tag_id}"):
                doc_mgr.delete_tag(tag_id, purge_from_docs=purge_from_docs)
                st.session_state[f'delete_tag_{tag_name}_opened'] = False
                if purge_from_docs:
                    queue_toast(f"已彻底删除标签「{tag_name}」（预设池 + 所有文档引用）")
                else:
                    queue_toast(f"已删除预设标签「{tag_name}」（文档中标签保留）")
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True,
                         key=f"del_tag_cancel_{tag_id}"):
                st.session_state[f'delete_tag_{tag_name}_opened'] = False
                st.rerun()
    _dialog()


# ==================== 页面：总配置 ====================

def render_config_page():
    st.markdown('<h1 class="main-header">⚙️ 总配置</h1>', unsafe_allow_html=True)
    st.markdown("---")

    all_platforms = get_all_platforms()

    tab1, tab2, tab3, tab4 = st.tabs(["🎨 内容类型", "📊 平台指标", "🔧 系统参数", "🤖 AI配置"])

    with tab1:
        st.subheader("内容类型管理")
        st.caption("为每个平台定义可用的作品类型，创建任务时可选择")

        # ========== 内容类型诊断横幅 ==========
        valid_keys = set(all_platforms.keys())
        orphan_cts = config_mgr.get_orphan_content_type_platforms(valid_keys)
        ct_stats = config_mgr.get_content_types_platform_stats()
        ct_stats_html = ', '.join([f"`{s['platform']}`: {s['count']}条" for s in ct_stats])
        with st.expander("🔍 内容类型诊断（所有 platform 值及数量）", expanded=False):
            st.markdown(f"**当前 content_types 表中各 platform 分布：**")
            if ct_stats:
                for s in ct_stats:
                    badge_color = "#059669" if s['platform'] in valid_keys else "#dc2626"
                    badge_text = "✅ 合法" if s['platform'] in valid_keys else "⚠️ 不匹配"
                    st.markdown(
                        f"- platform = `{s['platform']}` — {s['count']} 条 "
                        f"<span style='background:{badge_color};color:#fff;"
                        f"padding:1px 8px;border-radius:4px;font-size:0.8em;'>{badge_text}</span>",
                        unsafe_allow_html=True
                    )
            else:
                st.info("内容类型表为空")
            if orphan_cts:
                st.markdown("---")
                st.markdown("**⚠️ 检测到内容类型使用的 platform 值不在已注册平台列表中：**")
                for oc in orphan_cts:
                    st.markdown(f"- `{oc['platform']}`: {oc['count']} 条内容类型")
                st.markdown("**这通常是因为平台 key 被修改或账号先于自定义平台创建。**")
                st.markdown("**下方提供一键迁移工具。**")

        if orphan_cts:
            st.markdown(
                '<div style="background:#78350f;border:1px solid #f59e0b;border-radius:8px;'
                'padding:14px 18px;margin-bottom:16px;color:#fef3c7;">'
                '⚠️ <b>检测到内容类型的 platform 值与已注册平台不匹配！</b>'
                ' 请在下方迁移。</div>',
                unsafe_allow_html=True
            )
            with st.expander(f"🔧 内容类型迁移工具（共 {len(orphan_cts)} 组需要处理）", expanded=True):
                st.caption(
                    "以下内容类型的 platform 值不在任何已注册的平台列表中。"
                    "这通常是因为创建自定义平台前已经录入了内容类型。"
                    "请将它们迁移到正确的平台 key。"
                )
                for oc in orphan_cts:
                    col_a, col_b, col_c = st.columns([3, 2, 1])
                    with col_a:
                        st.markdown(
                            f"📂 **{oc['count']} 条内容类型** "
                            f"<span style='color:#fbbf24;font-size:0.85em;'>"
                            f"当前 platform: `{oc['platform']}`</span>",
                            unsafe_allow_html=True
                        )
                    with col_b:
                        target = st.selectbox(
                            "迁移到平台",
                            list(all_platforms.keys()),
                            format_func=lambda x: f"{all_platforms[x]} ({x})",
                            key=f"ct_migrate_target_{oc['platform']}"
                        )
                    with col_c:
                        if st.button("迁移", key=f"ct_migrate_{oc['platform']}", use_container_width=True):
                            n = config_mgr.batch_update_content_types_platform(oc['platform'], target)
                            if n == 0:
                                st.warning(f"源 `{oc['platform']}` 的内容类型在目标 `{target}` 下已有同名记录，已自动删除重复项（保留目标平台版本）")
                            else:
                                st.success(f"✅ 已迁移 {n} 条内容类型（platform: `{oc['platform']}` → `{target}`）")
                            st.cache_data.clear()
                            st.rerun()
                st.markdown("---")
                # 反向迁移：把某个合法平台的内容类型全部迁到另一个平台
                st.markdown("**反向迁移（将源平台的所有内容类型合并到目标平台）：**")
                b1, b2, b3 = st.columns(3)
                with b1:
                    src_plat = st.selectbox("源平台", list(all_platforms.keys()),
                                            format_func=lambda x: f"{all_platforms[x]} ({x})",
                                            key="ct_src_plat")
                with b2:
                    dst_plat = st.selectbox("目标平台", list(all_platforms.keys()),
                                            format_func=lambda x: f"{all_platforms[x]} ({x})",
                                            key="ct_dst_plat")
                with b3:
                    if st.button("⚡ 执行合并迁移", use_container_width=True):
                        n = config_mgr.batch_update_content_types_platform(src_plat, dst_plat)
                        st.success(f"已迁移 {n} 条内容类型（源: `{src_plat}` → 目标: `{dst_plat}`）")
                        st.cache_data.clear()
                        st.rerun()
                st.caption("⚠️ 注意：迁移是单向的，源平台的内容类型会被全部移到目标平台下。")
            st.markdown("---")

        for platform_key, platform_name in get_all_platforms().items():
            ctypes = config_mgr.get_content_types(platform_key)
            st.markdown(f"### {platform_name} <span style='color:#94a3b8;font-size:0.8em;font-weight:400;'>(key: `{platform_key}`，共 {len(ctypes)} 条)</span>",
                        unsafe_allow_html=True)

            for ct in ctypes:
                c1, c2 = st.columns([4, 1])
                with c1:
                    st.markdown(f"{'⭐' if ct['is_default'] else '•'} **{ct['type_name']}** - {ct['type_desc']}")
                with c2:
                    if st.button("🗑️", key=f"del_ct_{ct['id']}", help="删除"):
                        modal_confirm(
                            f"del_ct_conf_{ct['id']}", "删除内容类型",
                            f"确定要删除内容类型「{ct['type_name']}」吗？\n\n该平台的任务与选题将无法再选择此类型，此操作不可撤销。",
                            confirm_label="删除", danger=True,
                            on_confirm=lambda cid=ct['id']: _do_delete_content_type(cid)
                        )

            nct_col1, _nct_sp = st.columns([1, 3])
            with nct_col1:
                if st.button("➕ 添加内容类型", key=f"open_new_ct_{platform_key}", use_container_width=True):
                    new_content_type_modal(platform_key, platform_name)
            st.markdown("---")

    with tab2:
        st.subheader("平台指标配置")
        st.caption("配置每个平台的数据输入字段和判定指标，禁用后字段将在作品录入和诊断中隐藏")

        for platform_key, platform_name in get_all_platforms().items():
            with st.container():
                st.markdown(f"### {platform_name}")
                metrics = config_mgr.get_platform_metrics(platform_key)

                show_hidden = st.checkbox(
                    f"📂 显示已隐藏字段",
                    key=f"show_hidden_{platform_key}",
                    value=False
                )

                active_metrics = [m for m in metrics if m['is_enabled']]
                hidden_metrics = [m for m in metrics if not m['is_enabled']]

                if active_metrics:
                    header_html = '<div style="display:grid;grid-template-columns:3fr 2fr 1fr 1fr 1fr 0.5fr 0.8fr;gap:8px;padding:8px 12px;background:rgba(79,140,255,0.15);border-radius:6px;font-weight:600;font-size:0.85em;margin-bottom:4px;">'
                    header_html += '<div>📊 指标名称</div><div>🔑 Key</div><div>📋 类型</div><div>✅ 启用</div><div>🎯 参与判定</div><div>🔢 排序</div><div>🗑️ 操作</div>'
                    header_html += '</div>'
                    st.html(header_html)

                for m in active_metrics:
                    row_key = f"metric_{m['id']}"
                    with st.container():
                        rc1, rc2, rc3, rc4, rc5, rc6, rc7 = st.columns([3, 2, 1, 1, 1, 0.5, 0.8])
                        with rc1:
                            st.markdown(f"**{m['metric_label']}**")
                        with rc2:
                            st.code(m['metric_key'], language=None)
                        with rc3:
                            type_color = {"number": "#4facfe", "percent": "#00f2fe", "text": "#a78bfa"}.get(m['metric_type'], "#95a5a6")
                            st.markdown(f'<span style="background:{type_color};padding:2px 8px;border-radius:4px;font-size:0.8em;">{m["metric_type"]}</span>', unsafe_allow_html=True)
                        with rc4:
                            new_enabled = st.toggle(
                                "启用",
                                value=bool(m['is_enabled']),
                                key=f"enable_{m['id']}",
                                label_visibility="collapsed"
                            )
                            if new_enabled != bool(m['is_enabled']):
                                config_mgr.update_metric(m['id'], is_enabled=1 if new_enabled else 0)
                                if not new_enabled and m['is_judge_active']:
                                    config_mgr.update_metric(m['id'], is_judge_active=0)
                                st.success(f"已更新: {m['metric_label']} {'启用' if new_enabled else '禁用'}")
                                st.rerun()
                        with rc5:
                            if m['is_enabled']:
                                new_judge = st.toggle(
                                    "参与判定",
                                    value=bool(m['is_judge_active']),
                                    key=f"judge_{m['id']}",
                                    label_visibility="collapsed"
                                )
                                if new_judge != bool(m['is_judge_active']):
                                    config_mgr.update_metric(m['id'], is_judge_active=1 if new_judge else 0)
                                    st.success(f"已更新: {m['metric_label']} {'参与' if new_judge else '不参与'}判定")
                                    st.rerun()
                            else:
                                st.caption("已禁用")
                        with rc6:
                            st.markdown(f"**{m['sort_order']}**")
                        with rc7:
                            if st.button("🗑️ 删除", key=f"del_metric_{m['id']}", use_container_width=True):
                                trigger_confirm(f"del_metric_{m['id']}")

                    # 删除确认对话框
                    cfm = confirm_dialog(
                        f"del_metric_{m['id']}",
                        "删除指标",
                        f"确定要删除指标「{m['metric_label']}」(`{m['metric_key']}`)吗？\n\n此操作不可撤销。删除后已录入的作品数据中该字段的值将保留（存储在 JSON 中），但新作品将不再显示该输入字段。",
                        confirm_label="删除", danger=True
                    )
                    if cfm is True:
                        config_mgr.delete_metric(m['id'])
                        st.success(f"已删除指标: {m['metric_label']}")
                        st.rerun()

                if show_hidden and hidden_metrics:
                    st.markdown("---")
                    st.markdown("#### 📂 已隐藏字段")
                    st.caption("以下字段已被禁用，不会在作品录入和诊断中显示")

                    for m in hidden_metrics:
                        hc1, hc2, hc3, hc4 = st.columns([3, 2, 1, 1])
                        with hc1:
                            st.markdown(f"**{m['metric_label']}** `{m['metric_key']}`")
                        with hc2:
                            st.caption(f"类型: {m['metric_type']} | 排序: {m['sort_order']}")
                        with hc3:
                            if st.button("🔄 恢复", key=f"restore_metric_{m['id']}"):
                                config_mgr.update_metric(m['id'], is_enabled=1)
                                st.success(f"已恢复: {m['metric_label']}")
                                st.rerun()
                        with hc4:
                            if st.button("🗑️ 删除", key=f"del_hidden_metric_{m['id']}"):
                                trigger_confirm(f"del_hidden_metric_{m['id']}")

                        # 删除确认对话框（隐藏字段）
                        cfm = confirm_dialog(
                            f"del_hidden_metric_{m['id']}",
                            "删除指标",
                            f"确定要删除指标「{m['metric_label']}」(`{m['metric_key']}`)吗？\n\n此操作不可撤销。",
                            confirm_label="删除", danger=True
                        )
                        if cfm is True:
                            config_mgr.delete_metric(m['id'])
                            st.success(f"已删除指标: {m['metric_label']}")
                            st.rerun()

                if not active_metrics and not hidden_metrics:
                    st.info("暂无指标配置")
                elif not active_metrics:
                    st.warning("所有字段均已隐藏，点击上方「显示已隐藏字段」进行恢复")

                # 新增指标（弹窗模式）
                st.markdown("---")
                nm_col1, _nm_sp = st.columns([1, 3])
                with nm_col1:
                    if st.button(f"➕ 新增指标（{platform_name}）", key=f"open_new_metric_{platform_key}",
                                 use_container_width=True):
                        new_metric_modal(platform_key, platform_name)

                st.markdown("---")

    with tab3:
        st.subheader("系统参数")
        configs = config_mgr.get_all_configs()

        for cfg in configs:
            c1, c2, c3 = st.columns([2, 3, 1])
            with c1:
                st.markdown(f"**{cfg['config_key']}**")
                st.caption(cfg['description'])
            with c2:
                new_val = st.text_input("值", value=cfg['config_value'], key=f"cfg_{cfg['id']}")
                if new_val != cfg['config_value']:
                    config_mgr.set_config(cfg['config_key'], new_val, cfg['config_type'], cfg['description'])
                    st.success(f"已更新: {cfg['config_key']}")
            with c3:
                st.markdown(f"`{cfg['config_type']}`")

    with tab4:
        st.subheader("🤖 AI模型配置")
        st.caption("配置AI大模型接口，用于运营诊断的智能分析")

        ai_service = get_ai_service()
        current_config = load_ai_config()

        # 连接状态
        st.markdown("#### 📡 连接状态")
        if current_config['api_key']:
            st.success(f"✅ 已配置 | 提供商: {current_config['api_provider']} | 模型: {current_config['model_name']}")
        else:
            st.warning("⚠️ 未配置API Key，AI诊断功能不可用")

        # 配置表单
        st.markdown("---")
        st.markdown("#### ⚙️ 参数配置")

        with st.form("ai_config_form"):
            ac1, ac2 = st.columns(2)
            with ac1:
                ai_provider = st.selectbox(
                    "API提供商",
                    ["openai", "deepseek", "zhipu", "custom"],
                    index=["openai", "deepseek", "zhipu", "custom"].index(current_config['api_provider']),
                    help="选择API提供商，会自动填充默认地址"
                )

                # 根据提供商自动填充
                provider_defaults = {
                    'openai': {'base': 'https://api.openai.com/v1', 'model': 'gpt-4o-mini'},
                    'deepseek': {'base': 'https://api.deepseek.com/v1', 'model': 'deepseek-chat'},
                    'zhipu': {'base': 'https://open.bigmodel.cn/api/paas/v4', 'model': 'glm-4-flash'},
                    'custom': {'base': '', 'model': ''}
                }

                env_api_key = get_env_api_key()
                if env_api_key:
                    st.success("✅ API Key 已从环境变量 OPENAI_API_KEY 读取（已隐藏）")
                    ai_key = None
                else:
                    st.warning("⚠️ 未检测到环境变量 OPENAI_API_KEY，请在下方填写并保存到 .env")
                    ai_key = st.text_input("API Key（仅写入 .env，不落库）", value="", type="password",
                                       placeholder="sk-xxxxxxxxxxxx")
                ai_base = st.text_input("API Base URL", value=current_config['api_base'],
                                        placeholder="https://api.openai.com/v1")

            with ac2:
                ai_model = st.text_input("模型名称", value=current_config['model_name'],
                                         placeholder="gpt-4o-mini")
                ai_temp = st.slider("Temperature (随机性)", 0.0, 1.0, float(current_config['temperature']), 0.1,
                                    help="0=最稳定, 1=最随机")
                ai_max_tokens = st.number_input("Max Tokens", min_value=500, max_value=8000,
                                                value=int(current_config['max_tokens']), step=500)
                ai_timeout = st.number_input("超时时间(秒)", min_value=10, max_value=300,
                                         value=int(current_config['timeout']), step=5,
                                         help="AI学习会生成长摘要，建议 ≥120 秒；过短会报 Request timed out")
                ai_embedding = st.text_input("Embedding 模型", value=current_config.get('embedding_model', 'text-embedding-3-small'),
                                             placeholder="text-embedding-3-small",
                                             help="RAG 语义检索使用的向量化模型")

            rc1, rc2 = st.columns(2)
            with rc1:
                ai_retry = st.number_input("重试次数", min_value=0, max_value=5,
                                           value=int(current_config['retry_count']), step=1)
            with rc2:
                ai_retry_delay = st.number_input("重试延迟(秒)", min_value=0.5, max_value=10.0,
                                                 value=float(current_config['retry_delay']), step=0.5)

            btn_col1, btn_col2 = st.columns(2)
            with btn_col1:
                submitted = st.form_submit_button("💾 保存配置", type="primary")
            with btn_col2:
                test_clicked = st.form_submit_button("🧪 测试连接")

            if submitted:
                if ai_key and not env_api_key:
                    set_env_api_key(ai_key)
                new_config = {
                    'api_provider': ai_provider,
                    'api_base': ai_base,
                    'model_name': ai_model,
                    'temperature': ai_temp,
                    'max_tokens': ai_max_tokens,
                    'timeout': ai_timeout,
                    'retry_count': ai_retry,
                    'retry_delay': ai_retry_delay,
                    'embedding_model': ai_embedding
                }
                if save_ai_config(new_config):
                    ai_service.reload_config()
                    st.success("✅ AI配置已保存！")
                    st.rerun()
                else:
                    st.error("保存失败")

            if test_clicked:
                # 先保存再测试
                if ai_key and not env_api_key:
                    set_env_api_key(ai_key)
                new_config = {
                    'api_provider': ai_provider,
                    'api_base': ai_base,
                    'model_name': ai_model,
                    'temperature': ai_temp,
                    'max_tokens': ai_max_tokens,
                    'timeout': ai_timeout,
                    'retry_count': ai_retry,
                    'retry_delay': ai_retry_delay,
                    'embedding_model': ai_embedding
                }
                save_ai_config(new_config)
                ai_service.reload_config()

                with st.spinner("正在测试连接..."):
                    result = ai_service.test_connection()
                    if result['success']:
                        st.success(f"✅ {result['message']}")
                    else:
                        st.error(f"❌ {result['message']}")

        # 快速配置模板
        st.markdown("---")
        st.markdown("#### 🚀 快速配置模板")
        st.caption("点击下方按钮快速填充常见配置")

        template_col1, template_col2, template_col3 = st.columns(3)
        with template_col1:
            if st.button("OpenAI (GPT-4o-mini)", key="tpl_openai"):
                modal_confirm(
                    "tpl_openai_conf", "应用OpenAI模板",
                    "将应用 OpenAI (GPT-4o-mini) 推荐配置（API Key 从环境变量读取，不受影响）。确定继续吗？",
                    confirm_label="应用",
                    on_confirm=lambda: _do_apply_ai_template('openai')
                )

        with template_col2:
            if st.button("DeepSeek", key="tpl_deepseek"):
                modal_confirm(
                    "tpl_deepseek_conf", "应用DeepSeek模板",
                    "将应用 DeepSeek (deepseek-chat) 推荐配置（API Key 从环境变量读取，不受影响）。确定继续吗？",
                    confirm_label="应用",
                    on_confirm=lambda: _do_apply_ai_template('deepseek')
                )

        with template_col3:
            if st.button("智谱GLM", key="tpl_zhipu"):
                modal_confirm(
                    "tpl_zhipu_conf", "应用智谱GLM模板",
                    "将应用 智谱GLM (glm-4-flash) 推荐配置（API Key 从环境变量读取，不受影响）。确定继续吗？",
                    confirm_label="应用",
                    on_confirm=lambda: _do_apply_ai_template('zhipu')
                )


# ==================== 页面：数据管理 ====================

def render_data_page():
    st.markdown('<h1 class="main-header">💾 数据管理</h1>', unsafe_allow_html=True)
    st.caption("数据库备份、归档、导出管理")

    # 归档统计
    st.markdown("#### 📦 数据归档")
    archive_stats = get_archive_stats()
    ac1, ac2, ac3 = st.columns(3)
    ac1.markdown(f'<div class="stat-card stat-card-blue"><h3>📋 已归档任务</h3><h2>{archive_stats["tasks"]}</h2></div>', unsafe_allow_html=True)
    ac2.markdown(f'<div class="stat-card stat-card-purple"><h3>📚 已归档作品</h3><h2>{archive_stats["works"]}</h2></div>', unsafe_allow_html=True)
    ac3.markdown(f'<div class="stat-card stat-card-green"><h3>🔍 已归档诊断</h3><h2>{archive_stats["diagnosis"]}</h2></div>', unsafe_allow_html=True)
    st.caption("💡 超过3个月的数据会自动归档，保持主库查询速度")

    # 备份管理
    st.markdown("---")
    st.markdown("#### 🗄️ 备份管理")
    st.caption("系统每天自动备份一次，保留最近30天的备份")

    backups = get_backup_list()
    if not backups:
        st.info("暂无备份记录，下次启动时将自动创建")
    else:
        st.markdown(f"**共 {len(backups)} 个备份文件**")

        for bk in backups:
            with st.container():
                bc1, bc2, bc3, bc4 = st.columns([3, 2, 1, 0.8])
                with bc1:
                    st.markdown(f"📄 `{bk['filename']}`")
                with bc2:
                    st.markdown(f"📅 {bk['date']}")
                with bc3:
                    st.markdown(f"💾 {bk['size']/1024:.1f}KB")
                with bc4:
                    if st.button("🗑️ 删除", key=f"del_bk_{bk['filename']}"):
                        trigger_confirm(f"del_bk_conf_{bk['filename']}")

                cfm_del = confirm_dialog(
                    f"del_bk_conf_{bk['filename']}",
                    "删除备份文件",
                    f"确定要删除备份「{bk['filename']}」吗？此操作不可撤销。",
                    confirm_label="删除", danger=True
                )
                if cfm_del is True:
                    from db_schema import BACKUP_DIR
                    bk_path = os.path.join(BACKUP_DIR, bk['filename'])
                    try:
                        os.remove(bk_path)
                        st.success(f"✅ 已删除备份: {bk['filename']}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"删除失败: {str(e)}")

        st.markdown("---")
        selected_backup = st.selectbox(
            "选择备份文件进行恢复",
            [bk['filename'] for bk in backups],
            key="restore_select"
        )
        if st.button("🔄 恢复选中的备份", type="primary"):
            with st.spinner("正在恢复..."):
                success, msg = restore_from_backup(selected_backup)
                if success:
                    st.success(f"✅ {msg}，请重启应用")
                else:
                    st.error(f"❌ {msg}")

    # 手动备份
    st.markdown("---")
    if st.button("📸 立即创建备份"):
        from db_schema import _auto_backup, get_data_dir, get_db_path
        # 强制备份（绕过当天检查）
        import shutil
        from datetime import datetime as dt
        backup_name = f"odb_manual_{dt.now().strftime('%Y%m%d_%H%M%S')}.db"
        backup_path = os.path.join(get_data_dir(), "backups", backup_name)
        os.makedirs(os.path.dirname(backup_path), exist_ok=True)
        shutil.copy2(get_db_path(), backup_path)
        st.success(f"✅ 手动备份成功: {backup_name}")
        st.rerun()

    # CSV导出
    st.markdown("---")
    st.markdown("#### 📤 CSV数据导出")
    st.caption("导出任务、作品、诊断记录为CSV文件，方便复盘分析")

    ec1, ec2, ec3 = st.columns([2, 2, 2])
    with ec1:
        export_table = st.selectbox(
            "选择导出表",
            ["task_plans", "works", "diagnosis_records"],
            format_func=lambda x: {"task_plans": "📋 任务记录", "works": "📚 作品记录", "diagnosis_records": "🔍 诊断记录"}.get(x, x),
            key="export_table"
        )
    with ec2:
        export_start = st.date_input("开始日期（可选）", value=None, key="export_start")
    with ec3:
        export_end = st.date_input("结束日期（可选）", value=None, key="export_end")

    if st.button("📤 导出CSV", type="primary"):
        start_str = export_start.strftime('%Y-%m-%d') if export_start else None
        end_str = export_end.strftime('%Y-%m-%d') if export_end else None
        try:
            csv_path, row_count = export_to_csv(export_table, start_str, end_str)
            with open(csv_path, 'rb') as f:
                st.download_button(
                    "⬇️ 下载CSV文件",
                    data=f.read(),
                    file_name=os.path.basename(csv_path),
                    mime="text/csv"
                )
            st.success(f"✅ 导出成功！共 {row_count} 条记录")
        except Exception as e:
            st.error(f"导出失败: {str(e)}")

    # 开发工具：模拟数据生成
    st.markdown("---")
    st.markdown("#### 🛠️ 开发工具")
    st.caption("用于测试和演示的工具，生成包含不同状态的模拟任务数据")

    dev_col1, dev_col2 = st.columns(2)
    with dev_col1:
        if st.button("🎲 生成模拟任务数据", key="gen_mock_data", use_container_width=True):
            with st.spinner("正在生成模拟数据..."):
                try:
                    from task_planner import TaskPlanner
                    from datetime import datetime, timedelta

                    planner = TaskPlanner()
                    conn = get_connection()
                    cursor = conn.cursor()

                    # 清空现有任务及其关联数据
                    cursor.execute("DELETE FROM diagnosis_records")
                    cursor.execute("DELETE FROM works")
                    cursor.execute("DELETE FROM task_plans")
                    conn.commit()

                    # 获取账号ID
                    cursor.execute("SELECT id, platform FROM accounts")
                    accounts = cursor.fetchall()

                    cursor.execute("SELECT id, platform FROM content_types")
                    content_types = cursor.fetchall()

                    if not accounts:
                        # 创建默认账号
                        default_accounts = [
                            ("抖音主号-科技解说", "douyin"),
                            ("抖音副号-生活日常", "douyin"),
                            ("小红书-穿搭达人", "xiaohongshu"),
                            ("小红书-读书笔记", "xiaohongshu"),
                            ("视频号-品牌宣传", "wechat_video")
                        ]
                        for name, platform in default_accounts:
                            cursor.execute('''
                                INSERT OR IGNORE INTO accounts (account_name, platform, account_desc)
                                VALUES (?, ?, ?)
                            ''', (name, platform, "模拟账号"))
                        conn.commit()
                        cursor.execute("SELECT id, platform FROM accounts")
                        accounts = cursor.fetchall()

                    # 获取内容类型
                    if not content_types:
                        cursor.execute("SELECT id, platform FROM content_types")
                        content_types = cursor.fetchall()

                    conn.close()

                    today = datetime.now().strftime('%Y-%m-%d')
                    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
                    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')

                    # 准备四种状态的任务
                    mock_tasks = [
                        # 未开始
                        {'date': tomorrow, 'name': '【未开始】科技类AI工具评测', 'plan': 3, 'submitted': 0, 'status': 'not_started', 'desc': '评测最新AI工具', 'priority': 2},
                        {'date': tomorrow, 'name': '【未开始】春日穿搭图文笔记', 'plan': 5, 'submitted': 0, 'status': 'not_started', 'desc': '春季穿搭分享', 'priority': 1},
                        # 进行中
                        {'date': today, 'name': '【进行中】Python编程教学', 'plan': 10, 'submitted': 4, 'status': 'in_progress', 'desc': 'Python从入门到实战', 'priority': 2},
                        {'date': today, 'name': '【进行中】读书笔记分享', 'plan': 4, 'submitted': 2, 'status': 'in_progress', 'desc': '本月读书分享', 'priority': 1},
                        {'date': today, 'name': '【进行中】品牌宣传片', 'plan': 2, 'submitted': 1, 'status': 'in_progress', 'desc': '品牌形象宣传视频', 'priority': 3},
                        # 已完成
                        {'date': yesterday, 'name': '【已完成】剪辑技巧教程', 'plan': 5, 'submitted': 5, 'status': 'completed', 'desc': '短视频剪辑技巧', 'priority': 2},
                        {'date': yesterday, 'name': '【已完成】护肤好物推荐', 'plan': 3, 'submitted': 3, 'status': 'completed', 'desc': '护肤好物测评', 'priority': 1},
                        # 已失败
                        {'date': yesterday, 'name': '【已失败】AI绘画教程', 'plan': 8, 'submitted': 2, 'status': 'failed', 'desc': 'AI绘画教程效果不佳', 'priority': 2},
                        {'date': yesterday, 'name': '【已失败】职场技能分享', 'plan': 6, 'submitted': 1, 'status': 'failed', 'desc': '职场技能数据不佳', 'priority': 1}
                    ]

                    created = 0
                    for i, task in enumerate(mock_tasks):
                        account = accounts[i % len(accounts)]
                        account_id = account[0]
                        platform = account[1]

                        platform_types = [ct for ct in content_types if ct[1] == platform]
                        ct_id = platform_types[i % max(len(platform_types), 1)][0] if platform_types else None

                        task_id = planner.create_task(
                            plan_date=task['date'],
                            task_name=task['name'],
                            plan_quantity=task['plan'],
                            account_id=account_id,
                            content_type_id=ct_id,
                            task_description=task['desc'],
                            priority=task['priority']
                        )

                        if task_id:
                            conn = get_connection()
                            cursor = conn.cursor()
                            if task['status'] == 'failed':
                                cursor.execute('''
                                    UPDATE task_plans
                                    SET submitted_quantity = ?, status = ?, updated_at = ?
                                    WHERE id = ?
                                ''', (task['submitted'], 'failed',
                                      datetime.now().strftime('%Y-%m-%d %H:%M:%S'), task_id))
                            else:
                                planner.update_task(task_id, submitted_quantity=task['submitted'])
                            conn.commit()
                            conn.close()
                            created += 1

                    st.success(f"✅ 成功生成 {created} 个模拟任务！")
                    st.info("💡 请切换到【📋 任务规划】页面查看效果")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as e:
                    st.error(f"生成失败: {str(e)}")
                    import traceback
                    traceback.print_exc()

    with dev_col2:
        if st.button("🗑️ 清空所有任务数据", key="clear_mock_data", use_container_width=True):
            trigger_confirm("clear_all_tasks_conf")

        confirm_clear = confirm_dialog(
            "clear_all_tasks_conf",
            "清空所有任务",
            "确定要清空所有任务数据吗？此操作不可撤销。",
            confirm_label="清空", danger=True
        )
        if confirm_clear is True:
            conn = get_connection()
            cursor = conn.cursor()
            # 级联删除：先删子表，再删主表
            cursor.execute("DELETE FROM diagnosis_records")
            cursor.execute("DELETE FROM works")
            cursor.execute("DELETE FROM task_plans")
            conn.commit()
            conn.close()
            st.cache_data.clear()
            st.toast("🗑️ 已清空所有任务数据（含作品和诊断记录）", icon="🗑️")
            st.rerun()

    # 显示当前状态分布
    st.markdown("---")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT status, COUNT(*) as count
        FROM task_plans
        GROUP BY status
    ''')
    status_stats = cursor.fetchall()
    conn.close()

    if status_stats:
        st.markdown("#### 📊 当前任务状态分布")
        status_labels = {
            'not_started': '⬜ 未开始',
            'in_progress': '🔄 进行中',
            'completed': '✅ 已完成',
            'over_completed': '🎉 超额完成',
            'failed': '❌ 已失败'
        }
        for status, count in status_stats:
            label = status_labels.get(status, status)
            color = STATUS_COLORS.get(status, '#95a5a6')
            st.markdown(f'<div style="display:flex;align-items:center;gap:10px;margin:4px 0;"><span style="background-color:{color};color:white;padding:4px 12px;border-radius:12px;font-size:0.85em;">{label}</span><span>{count} 个任务</span></div>', unsafe_allow_html=True)


# ==================== 页面：选题库 ====================

def _topic_form_modal():
    """新建/编辑选题弹窗（原生模态对话框）"""
    editing_id = st.session_state.get('editing_topic_id')
    is_edit = editing_id is not None
    existing = topic_mgr.get_topic(editing_id) if is_edit else None
    all_platforms_map = get_all_platforms()

    @st.dialog("✏️ 编辑选题" if is_edit else "➕ 新建选题", width="large")
    def _dialog():
        if is_edit:
            st.markdown(f'<div class="odb-modal-info">ℹ️ 正在编辑选题 #{editing_id}（创建于 {existing["created_at"][:10] if existing else ""}）</div>',
                        unsafe_allow_html=True)
        ft1, ft2, ft3 = st.columns([3, 2, 2])
        with ft1:
            title = st.text_input("选题标题 *", value=existing['title'] if existing else '',
                                  key="topic_form_title")
        with ft2:
            platform_options = [''] + list(all_platforms_map.keys())
            topic_platform = st.selectbox("平台", platform_options,
                format_func=lambda x: "全部平台" if not x else all_platforms_map.get(x, x),
                index=platform_options.index(existing['platform']) if existing and existing['platform'] in platform_options else 0,
                key="topic_form_platform")
        with ft3:
            topic_categories = topic_mgr.get_categories() or ['通用']
            cat_options = list(set(topic_categories + ['通用', '热点追踪', '产品测评', '知识科普', '生活分享']))
            topic_category = st.selectbox("分类", cat_options,
                index=cat_options.index(existing['category']) if existing and existing['category'] in cat_options else cat_options.index('通用'),
                key="topic_form_category")

        fd1, fd2, fd3 = st.columns([2, 2, 2])
        with fd1:
            content_types = config_mgr.get_content_types(topic_platform) if topic_platform else []
            ct_options = [''] + [ct['id'] for ct in content_types]
            ct_labels = {ct['id']: ct['type_name'] for ct in content_types}
            topic_ct = st.selectbox("作品类型", ct_options,
                format_func=lambda x: ct_labels.get(x, '不限') if x else '不限',
                key="topic_form_ct")
        with fd2:
            accounts_list = [(a['id'], a['account_name']) for a in account_mgr.get_all_accounts()]
            acc_options = [None] + [a[0] for a in accounts_list]
            topic_acc = st.selectbox("归属账号", acc_options,
                format_func=lambda x: dict(accounts_list).get(x, '不限') if x else '不限',
                index=acc_options.index(existing['account_id']) if existing and existing['account_id'] in acc_options else 0,
                key="topic_form_account")
        with fd3:
            topic_priority = st.selectbox("优先级", [0, 1, 2, 3],
                format_func=lambda x: TOPIC_PRIORITY.get(x, str(x)),
                index=existing['priority'] if existing else 0,
                key="topic_form_priority")

        topic_desc = st.text_area("选题描述", value=existing['description'] if existing else '',
                                  height=100, key="topic_form_desc")
        topic_tags = st.text_input("标签（逗号分隔）", value=existing['tags'] if existing else '',
                                   key="topic_form_tags")

        fs1, fs2 = st.columns(2)
        with fs1:
            if st.button("💾 保存", key="save_topic", type="primary", use_container_width=True):
                if not title.strip():
                    st.error("请输入选题标题")
                    return
                data = dict(title=title.strip(), platform=topic_platform,
                            content_type_id=topic_ct or None, category=topic_category,
                            description=topic_desc.strip(), tags=topic_tags.strip(),
                            priority=topic_priority, account_id=topic_acc)
                if is_edit:
                    topic_mgr.update_topic(editing_id, **data)
                    queue_toast("选题已更新")
                else:
                    topic_mgr.create_topic(**data)
                    queue_toast("选题已创建")
                st.session_state['show_topic_form'] = False
                st.session_state['editing_topic_id'] = None
                st.rerun()
        with fs2:
            if st.button("❌ 取消", key="cancel_topic", use_container_width=True):
                st.session_state['show_topic_form'] = False
                st.session_state['editing_topic_id'] = None
                st.rerun()
    _dialog()


def render_topic_library_page():
    st.markdown('<h1 class="main-header">💡 选题库</h1>', unsafe_allow_html=True)
    st.caption("管理内容选题创意，追踪选题状态，辅助选题决策")

    stats = topic_mgr.get_stats()
    all_platforms = get_all_platforms()

    # 统计卡片
    tc1, tc2, tc3, tc4 = st.columns(4)
    tc1.markdown(f'<div class="stat-card stat-card-blue"><h3>📋 总选题</h3><h2>{stats["total"]}</h2></div>', unsafe_allow_html=True)
    idea_count = stats['by_status'].get('idea', 0)
    tc2.markdown(f'<div class="stat-card stat-card-purple"><h3>💡 灵感池</h3><h2>{idea_count}</h2></div>', unsafe_allow_html=True)
    creating_count = stats['by_status'].get('creating', 0) + stats['by_status'].get('planned', 0)
    tc3.markdown(f'<div class="stat-card stat-card-orange"><h3>🎬 创作中</h3><h2>{creating_count}</h2></div>', unsafe_allow_html=True)
    published_count = stats['by_status'].get('published', 0)
    tc4.markdown(f'<div class="stat-card stat-card-green"><h3>✅ 已发布</h3><h2>{published_count}</h2></div>', unsafe_allow_html=True)

    # 操作按钮
    action_col1, action_col2, action_col3 = st.columns([1, 1, 3])
    with action_col1:
        if st.button("➕ 新建选题", key="add_topic_btn", use_container_width=True):
            st.session_state['show_topic_form'] = True
            st.session_state['editing_topic_id'] = None
            st.session_state['show_topic_import'] = False
            st.rerun()
    with action_col2:
        if st.button("📥 批量导入", key="import_topic_btn", use_container_width=True):
            st.session_state['show_topic_import'] = not st.session_state.get('show_topic_import', False)
            st.session_state['show_topic_form'] = False
            st.rerun()

    # 批量导入区域
    if st.session_state.get('show_topic_import'):
        with st.expander("📥 批量导入选题", expanded=True):
            st.markdown("**步骤**: 下载模板 → 填写数据 → 上传文件 → 确认导入")
            ic1, ic2 = st.columns([1, 1])
            with ic1:
                # 下载模板
                import csv as _csv
                import io as _io
                template_buf = _io.StringIO()
                writer = _csv.writer(template_buf)
                writer.writerow(['标题', '平台', '分类', '描述', '标签', '优先级', '来源'])
                writer.writerow(['AI工具评测：5款主流AI工具横评', 'douyin', '热点追踪', '评测ChatGPT/Claude/Gemini等AI工具的优缺点', 'AI,科技,评测', '2', 'manual'])
                writer.writerow(['春日穿搭灵感合集', 'xiaohongshu', '生活分享', '分享春季穿搭技巧和单品推荐', '穿搭,春季,时尚', '1', 'manual'])
                st.download_button(
                    "⬇️ 下载CSV模板",
                    data=template_buf.getvalue().encode('utf-8-sig'),
                    file_name="选题导入模板.csv",
                    mime="text/csv",
                    key="download_topic_template"
                )
            with ic2:
                uploaded_file = st.file_uploader("上传CSV文件", type=['csv'], key="topic_upload",
                                                  help="请按模板格式填写")
            if uploaded_file is not None:
                try:
                    raw = uploaded_file.read()
                    for enc in ['utf-8-sig', 'utf-8', 'gbk', 'gb2312']:
                        try:
                            text = raw.decode(enc)
                            break
                        except (UnicodeDecodeError, LookupError):
                            continue
                    reader = _csv.reader(_io.StringIO(text))
                    rows = list(reader)
                    if len(rows) < 2:
                        st.warning("文件为空或只有表头")
                    else:
                        header = [h.strip() for h in rows[0]]
                        st.caption(f"检测到表头: {', '.join(header)} | 数据行: {len(rows)-1} 行")
                        # 预览前5行
                        preview_data = rows[1:6]
                        if preview_data:
                            st.markdown("**预览（前5行）:**")
                            for r in preview_data:
                                st.caption(f"  {r}")

                        if st.button("✅ 确认导入", key="confirm_topic_import", type="primary"):
                            success, fail, skip = 0, 0, 0
                            for row in rows[1:]:
                                if not row or not row[0].strip():
                                    skip += 1
                                    continue
                                try:
                                    title = row[0].strip()
                                    platform = row[1].strip() if len(row) > 1 else ''
                                    category = row[2].strip() if len(row) > 2 else '通用'
                                    description = row[3].strip() if len(row) > 3 else ''
                                    tags = row[4].strip() if len(row) > 4 else ''
                                    priority = int(row[5]) if len(row) > 5 and row[5].strip().isdigit() else 0
                                    source = row[6].strip() if len(row) > 6 else 'manual'
                                    if source not in ('manual', 'ai', 'trending'):
                                        source = 'manual'
                                    topic_mgr.create_topic(
                                        title=title, platform=platform, category=category,
                                        description=description, tags=tags,
                                        priority=priority, source=source
                                    )
                                    success += 1
                                except Exception:
                                    fail += 1
                            st.success(f"✅ 导入完成：成功 {success} 条，跳过 {skip} 条，失败 {fail} 条")
                            if fail > 0:
                                st.warning(f"失败 {fail} 条请检查数据格式")
                            st.session_state['show_topic_import'] = False
                            st.rerun()
                except Exception as e:
                    st.error(f"文件解析失败: {str(e)}")

    # 新建/编辑选题弹窗
    if st.session_state.get('show_topic_form'):
        _topic_form_modal()

    st.markdown("---")

    # 筛选栏
    all_topics = topic_mgr.get_all_topics()
    if not all_topics and not st.session_state.get('show_topic_form'):
        st.info("📭 暂无选题，点击「新建选题」开始添加")
        return

    # 批量选择状态
    if 'topic_selected' not in st.session_state:
        st.session_state['topic_selected'] = set()

    # 批量操作栏 + 筛选
    fb1, fb2, fb3, fb4, fb5, fb6 = st.columns([2, 1, 1, 1, 1, 1])
    with fb1:
        topic_search = st.text_input("🔍 搜索", key="topic_search", placeholder="标题/描述/标签...",
                                      label_visibility="collapsed").strip()
    with fb2:
        topic_filter_plat = st.selectbox("平台", [''] + list(all_platforms.keys()),
            format_func=lambda x: "全部平台" if not x else all_platforms.get(x, x),
            key="topic_filter_plat")
    with fb3:
        topic_cats = sorted(set(t['category'] for t in all_topics))
        topic_filter_cat = st.selectbox("分类", [''] + topic_cats,
            format_func=lambda x: "全部分类" if not x else x, key="topic_filter_cat")
    with fb4:
        topic_filter_status = st.selectbox("状态", [''] + list(TOPIC_STATUS.keys()),
            format_func=lambda x: "全部状态" if not x else TOPIC_STATUS.get(x, x), key="topic_filter_status")
    with fb5:
        if st.button("☑️ 全选", key="topic_select_all", use_container_width=True):
            st.session_state['topic_selected'] = set(t['id'] for t in all_topics)
            st.rerun()
    with fb6:
        if st.button("🧹 清空选择", key="topic_clear_sel", use_container_width=True):
            st.session_state['topic_selected'] = set()
            st.rerun()

    # 批量操作按钮
    if st.session_state['topic_selected']:
        sel_count = len(st.session_state['topic_selected'])
        bc1, bc2, bc3, bc4 = st.columns(4)
        with bc1:
            if st.button(f"📋 标记待创作 ({sel_count})", key="batch_planned", use_container_width=True):
                topic_mgr.batch_update_status(list(st.session_state['topic_selected']), 'planned')
                st.session_state['topic_selected'] = set()
                st.success(f"已标记 {sel_count} 个选题为待创作")
                st.rerun()
        with bc2:
            if st.button(f"✅ 标记已发布 ({sel_count})", key="batch_published", use_container_width=True):
                topic_mgr.batch_update_status(list(st.session_state['topic_selected']), 'published')
                st.session_state['topic_selected'] = set()
                st.success(f"已标记 {sel_count} 个选题为已发布")
                st.rerun()
        with bc3:
            if st.button(f"📦 归档 ({sel_count})", key="batch_archive", use_container_width=True):
                topic_mgr.batch_update_status(list(st.session_state['topic_selected']), 'archived')
                st.session_state['topic_selected'] = set()
                st.success(f"已归档 {sel_count} 个选题")
                st.rerun()
        with bc4:
            if st.button(f"🗑️ 删除 ({sel_count})", key="batch_delete_topic", use_container_width=True):
                trigger_confirm("batch_del_topic_conf")
            confirm_del = confirm_dialog("batch_del_topic_conf", "批量删除选题",
                f"确定要删除选中的 {sel_count} 个选题吗？此操作不可撤销。",
                confirm_label="删除", danger=True)
            if confirm_del is True:
                topic_mgr.batch_delete(list(st.session_state['topic_selected']))
                st.session_state['topic_selected'] = set()
                st.toast("🗑️ 已删除选中选题", icon="🗑️")
                st.rerun()

    # 筛选逻辑
    filtered = all_topics
    if topic_search:
        filtered = [t for t in filtered if topic_search.lower() in t['title'].lower()
                    or topic_search.lower() in t['description'].lower()
                    or topic_search.lower() in t['tags'].lower()]
    if topic_filter_plat:
        filtered = [t for t in filtered if t['platform'] == topic_filter_plat]
    if topic_filter_cat:
        filtered = [t for t in filtered if t['category'] == topic_filter_cat]
    if topic_filter_status:
        filtered = [t for t in filtered if t['status'] == topic_filter_status]

    st.caption(f"共 {len(all_topics)} 条，筛选 {len(filtered)} 条，已选中 {len(st.session_state['topic_selected'])} 条")
    st.markdown("---")

    # 模块联动：批量获取选题→最新关联任务映射（展示任务进度）
    _linked_tasks_map = topic_mgr.get_linked_tasks_map([t['id'] for t in filtered])

    # 选题列表
    for i, t in enumerate(filtered):
        with st.container():
            is_selected = t['id'] in st.session_state['topic_selected']
            tc1, tc2, tc3 = st.columns([0.5, 5, 2])
            with tc1:
                checked = st.checkbox("选择", value=is_selected, key=f"topic_sel_{t['id']}",
                                       label_visibility="collapsed")
                if checked:
                    st.session_state['topic_selected'].add(t['id'])
                else:
                    st.session_state['topic_selected'].discard(t['id'])
            with tc2:
                status_label = TOPIC_STATUS.get(t['status'], t['status'])
                source_label = TOPIC_SOURCE.get(t['source'], t['source'])
                plat_label = all_platforms.get(t['platform'], '全部') if t['platform'] else '全部'
                tags_html = ""
                if t['tags']:
                    tag_list = _split_tags(t['tags'])
                    tags_html = " ".join([f'<span style="background:#e3f2fd;color:#1565c0;padding:2px 8px;border-radius:8px;font-size:0.8em;">{tag}</span>' for tag in tag_list])
                account_info = f"👤 {t.get('account_name', '未分配')}" if t.get('account_name') else "👤 未分配"
                ct_info = f" | 📝 {t.get('content_type_name', '')}" if t.get('content_type_name') else ""
                # 联动信息：展示该选题最新关联的任务及进度
                linked_html = ""
                _lt = _linked_tasks_map.get(t['id'])
                if _lt:
                    _lt_done = _lt.get('submitted_quantity') or 0
                    _lt_plan = _lt.get('plan_quantity') or 0
                    linked_html = (f' <span style="background:#fff3e0;color:#e65100;padding:2px 8px;'
                                   f'border-radius:8px;font-size:0.8em;">📋 任务:{_lt["task_name"]} '
                                   f'({_lt_done}/{_lt_plan})</span>')
                st.markdown(
                    f'<div style="padding:6px 0;">'
                    f'<span style="font-size:1.05em;font-weight:600;">{i+1}. {t["title"]}</span>'
                    f' <span style="font-size:0.85em;">{status_label}</span>'
                    f' <span style="font-size:0.85em;color:#888;">{source_label} | 📌 {plat_label} | 📁 {t["category"]}{ct_info} | {account_info}</span>'
                    f' {tags_html}'
                    f' {linked_html}'
                    f'</div>', unsafe_allow_html=True)
                if t['description']:
                    st.caption(f"📝 {t['description'][:100]}{'...' if len(t['description']) > 100 else ''}")
                if t.get('performance_note'):
                    st.caption(f"📊 {t['performance_note'][:100]}")
            with tc3:
                ed0, ed1, ed2 = st.columns(3)
                with ed0:
                    if st.button("📋", key=f"gen_task_{t['id']}",
                                 help="生成任务：跳转到任务规划，自动预关联此选题"):
                        st.session_state['pending_task_topic_id'] = t['id']
                        st.session_state['_nav_target'] = '📋 任务规划'
                        st.rerun()
                with ed1:
                    if st.button("✏️", key=f"edit_topic_{t['id']}", help="编辑"):
                        for _k in ['topic_form_title', 'topic_form_platform', 'topic_form_category',
                                   'topic_form_ct', 'topic_form_account', 'topic_form_priority',
                                   'topic_form_desc', 'topic_form_tags']:
                            st.session_state.pop(_k, None)
                        st.session_state['show_topic_form'] = True
                        st.session_state['editing_topic_id'] = t['id']
                        st.rerun()
                with ed2:
                    if st.button("🗑️", key=f"del_topic_{t['id']}", help="删除"):
                        trigger_confirm(f"del_topic_conf_{t['id']}")
                    confirm_del = confirm_dialog(f"del_topic_conf_{t['id']}", "删除选题",
                        f"确定要删除选题「{t['title']}」吗？",
                        confirm_label="删除", danger=True)
                    if confirm_del is True:
                        topic_mgr.delete_topic(t['id'])
                        st.session_state['topic_selected'].discard(t['id'])
                        st.toast("🗑️ 已删除", icon="🗑️")
                        st.rerun()
            st.markdown("---")
# ==================== 页面：作品管理库 ====================

def _do_delete_work(work_id, work_title):
    """删除单个作品（弹窗回调，同时清理关联视频文件）"""
    ok = work_mgr.delete_work(work_id)
    if ok:
        queue_toast(f"已删除作品「{work_title}」", icon="🗑️")
    else:
        queue_toast("删除失败，请重试", icon="❌")
    st.cache_data.clear()


def _do_batch_delete_works(work_ids):
    """批量删除作品（弹窗回调，同时清理关联视频文件）"""
    n = work_mgr.batch_delete_works(work_ids)
    if n > 0:
        queue_toast(f"已批量删除 {n} 条作品", icon="🗑️")
    else:
        queue_toast("批量删除失败，请重试", icon="❌")
    st.cache_data.clear()


VIDEO_IMPORT_EXTS = ['mp4', 'mov', 'avi', 'mkv', 'webm', 'flv', 'wmv', 'm4v', 'mpg', 'mpeg', '3gp', 'ts']


def _do_video_batch_import(files, account_id, account_name, task_id):
    """多格式视频批量导入（弹窗回调）

    - 视频文件保存到账号目录（按日期归档）
    - 每个视频自动创建一条作品记录并关联视频（实现作品管理库统一管理）
    - task_id 为 'auto' 时自动创建一个「视频导入」任务
    返回 (成功数, 失败数)
    """
    success, fail = 0, 0
    conn = get_connection()
    cursor = conn.cursor()

    try:
        # 处理自动创建任务
        if task_id == 'auto':
            auto_name = f"视频导入 {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            cursor.execute('''
                INSERT INTO task_plans
                (plan_date, account_id, task_name, plan_quantity, submitted_quantity,
                 status, priority, task_description)
                VALUES (?, ?, ?, ?, 0, 'not_started', 0, '视频批量导入自动创建')
            ''', (datetime.now().strftime('%Y-%m-%d'), account_id, auto_name, len(files)))
            conn.commit()
            task_id = cursor.lastrowid

        for f in files:
            try:
                vid_rel, vid_size, _ext = save_video_file(f, account_id=account_id,
                                                          account_name=account_name)
                title = os.path.splitext(os.path.basename(f.name))[0] or f"导入视频 {success + 1}"
                # 继承任务的选题（选题→作品联动）
                cursor.execute("SELECT topic_id, content_type_id FROM task_plans WHERE id = ?", (task_id,))
                trow = cursor.fetchone()
                t_topic = trow[0] if trow and trow[0] else None
                t_ct = trow[1] if trow and trow[1] else None
                cursor.execute('''
                    INSERT INTO works (task_id, work_title, content_type_id, publish_time,
                                       video_path, video_size, topic_id, creator)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '视频导入')
                ''', (task_id, title, t_ct,
                      datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                      vid_rel, vid_size, t_topic))
                conn.commit()
                success += 1
            except Exception as _e:
                logger.error(f"视频导入失败 {getattr(f, 'name', '?')}: {_e}")
                fail += 1

        # 更新任务提交数量
        if success > 0 and task_id:
            try:
                cursor.execute("SELECT COUNT(*) FROM works WHERE task_id = ?", (task_id,))
                cnt = cursor.fetchone()[0]
                cursor.execute("UPDATE task_plans SET submitted_quantity = ? WHERE id = ?", (cnt, task_id))
                conn.commit()
            except Exception:
                pass
    except Exception as e:
        logger.error(f"视频批量导入异常: {e}")
    finally:
        conn.close()

    return success, fail


def video_batch_import_modal():
    """多格式视频批量导入弹窗（原生模态对话框）"""
    accounts = account_mgr.get_all_accounts()

    @st.dialog("🎬 视频批量导入", width="large")
    def _dialog():
        st.markdown('<div class="odb-modal-info">ℹ️ 支持 MP4/MOV/AVI/MKV/WebM 等主流格式，'
                    '不限大小；导入后自动按「账号/日期」归档并创建作品记录</div>',
                    unsafe_allow_html=True)
        if not accounts:
            st.warning("暂无账号，请先到「账号管理」创建账号")
            return

        acc_opts = {a['id']: f"{get_platform_icon(a['platform'])} {a['account_name']} ({a['platform_label']})"
                    for a in accounts}
        vi_acc = st.selectbox("目标账号 *", list(acc_opts.keys()),
                              format_func=lambda x: acc_opts.get(x, str(x)), key="vi_account")
        acc_name = next((a['account_name'] for a in accounts if a['id'] == vi_acc), '')

        # 任务选择：自动创建 / 关联已有任务
        conn = get_connection()
        cur = conn.cursor()
        cur.execute('''SELECT id, task_name, plan_date FROM task_plans
                       WHERE account_id = ? ORDER BY created_at DESC LIMIT 30''', (vi_acc,))
        acc_tasks = cur.fetchall()
        conn.close()

        task_opts = {0: '➕ 自动创建「视频导入」任务'}
        for tid, tname, tdate in acc_tasks:
            task_opts[tid] = f"📋 {tname}（{tdate}）"
        vi_task = st.selectbox("关联任务", list(task_opts.keys()),
                               format_func=lambda x: task_opts.get(x, str(x)), key="vi_task",
                               help="导入的视频将创建为该任务下的作品记录，并自动继承任务关联的选题")

        files = st.file_uploader("选择视频文件（可按住 Ctrl 多选）",
                                 type=VIDEO_IMPORT_EXTS, accept_multiple_files=True,
                                 key="vi_files")
        if files:
            total_mb = sum(len(f.getvalue()) for f in files) / (1024 * 1024)
            st.info(f"📹 已选择 **{len(files)}** 个视频，总计 **{total_mb:.2f} MB**")
            with st.expander("查看文件清单", expanded=False):
                for f in files:
                    st.caption(f"• {f.name} ({len(f.getvalue())/(1024*1024):.2f} MB)")

            c1, c2 = st.columns(2)
            with c1:
                if st.button("✅ 开始导入", type="primary", use_container_width=True, key="vi_start"):
                    with st.spinner("正在导入视频..."):
                        ok, bad = _do_video_batch_import(files, vi_acc, acc_name,
                                                         'auto' if vi_task == 0 else vi_task)
                    if ok > 0:
                        queue_toast(f"视频导入完成：成功 {ok} 个" + (f"，失败 {bad} 个" if bad else ""))
                    else:
                        queue_toast("视频导入失败，请检查文件格式", icon="❌")
                    st.cache_data.clear()
                    st.rerun()
            with c2:
                if st.button("❌ 取消", use_container_width=True, key="vi_cancel"):
                    st.rerun()
    _dialog()


def render_work_library_page():
    st.markdown('<h1 class="main-header">📚 作品管理库</h1>', unsafe_allow_html=True)
    st.caption("查看所有账号的作品发布记录，了解作品表现和选题效果")

    all_platforms = get_all_platforms()
    accounts = account_mgr.get_all_accounts()

    # 统计概览
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM works")
    total_works = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(DISTINCT account_id) FROM task_plans WHERE id IN (SELECT DISTINCT task_id FROM works)")
    accounts_with_works = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM works WHERE diagnosis_signal IS NOT NULL AND diagnosis_signal != ''")
    diagnosed_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM works WHERE video_path IS NOT NULL AND video_path != ''")
    video_count = cursor.fetchone()[0]
    conn.close()

    wl1, wl2, wl3, wl4 = st.columns(4)
    wl1.markdown(f'<div class="stat-card stat-card-blue"><h3>📚 总作品</h3><h2>{total_works}</h2></div>', unsafe_allow_html=True)
    wl2.markdown(f'<div class="stat-card stat-card-purple"><h3>👥 涉及账号</h3><h2>{accounts_with_works}</h2></div>', unsafe_allow_html=True)
    wl3.markdown(f'<div class="stat-card stat-card-green"><h3>🔍 已诊断</h3><h2>{diagnosed_count}</h2></div>', unsafe_allow_html=True)
    wl4.markdown(f'<div class="stat-card stat-card-orange"><h3>🎬 视频数</h3><h2>{video_count}</h2></div>', unsafe_allow_html=True)

    st.markdown("---")

    # 操作按钮（弹窗模式）
    wl_act1, wl_act2, wl_act3, wl_act4 = st.columns([1, 1, 1, 3])
    with wl_act1:
        if st.button("📥 CSV导入", key="import_work_btn", use_container_width=True):
            st.session_state['show_work_import'] = not st.session_state.get('show_work_import', False)
            st.rerun()
    with wl_act2:
        if st.button("🎬 视频批量导入", key="open_video_import_btn", use_container_width=True):
            video_batch_import_modal()
    with wl_act3:
        show_vid_gallery = st.toggle("🎬 视频库", key="show_video_gallery", help="按账号/日期分组浏览视频")

    # 批量导入区域（CSV）
    if st.session_state.get('show_work_import'):
        with st.expander("📥 批量导入作品（CSV）", expanded=True):
            st.markdown("**步骤**: 下载模板 → 填写数据 → 上传文件 → 确认导入")
            st.caption("💡 填写说明：关联任务ID可在「任务规划」中查看；账号名/平台用于自动匹配已有账号；无关联任务时留空任务ID")

            wic1, wic2 = st.columns([1, 1])
            with wic1:
                import csv as _csv2
                import io as _io2
                template_buf2 = _io2.StringIO()
                writer2 = _csv2.writer(template_buf2)
                writer2.writerow(['作品标题', '关联任务ID', '账号名', '平台', '作品类型ID', '发布时间', '创作者', '诊断信号', '诊断结论'])
                writer2.writerow(['Python入门教程第1集', '1', '抖音主号-科技解说', 'douyin', '1', '12:00:00', '张三', '', ''])
                writer2.writerow(['春日穿搭分享-外套搭配', '2', '小红书-穿搭达人', 'xiaohongshu', '2', '18:30:00', '李四', 'normal', '表现良好，互动率高于平均水平'])
                st.download_button(
                    "⬇️ 下载CSV模板",
                    data=template_buf2.getvalue().encode('utf-8-sig'),
                    file_name="作品导入模板.csv",
                    mime="text/csv",
                    key="download_work_template"
                )
            with wic2:
                uploaded_work_file = st.file_uploader("上传CSV文件", type=['csv'], key="work_upload",
                                                      help="请按模板格式填写")

            if uploaded_work_file is not None:
                try:
                    raw2 = uploaded_work_file.read()
                    for enc in ['utf-8-sig', 'utf-8', 'gbk', 'gb2312']:
                        try:
                            text2 = raw2.decode(enc)
                            break
                        except (UnicodeDecodeError, LookupError):
                            continue
                    reader2 = _csv2.reader(_io2.StringIO(text2))
                    rows2 = list(reader2)
                    if len(rows2) < 2:
                        st.warning("文件为空或只有表头")
                    else:
                        header2 = [h.strip() for h in rows2[0]]
                        st.caption(f"检测到表头: {', '.join(header2)} | 数据行: {len(rows2)-1} 行")
                        preview2 = rows2[1:6]
                        if preview2:
                            st.markdown("**预览（前5行）:**")
                            for r in preview2:
                                st.caption(f"  {r}")

                        if st.button("✅ 确认导入", key="confirm_work_import", type="primary"):
                            success2, fail2, skip2 = 0, 0, 0
                            # 预加载账号映射（账号名 → account_id）
                            acc_map = {}
                            for a in accounts:
                                acc_map[a['account_name'].lower()] = a['id']
                            # 预加载任务映射（用于校验）
                            conn = get_connection()
                            cursor = conn.cursor()
                            cursor.execute("SELECT id, account_id FROM task_plans")
                            task_map = {row[0]: row[1] for row in cursor.fetchall()}
                            conn.close()

                            for row in rows2[1:]:
                                if not row or not row[0].strip():
                                    skip2 += 1
                                    continue
                                try:
                                    w_title = row[0].strip()
                                    task_id_raw = row[1].strip() if len(row) > 1 else ''
                                    acc_name = row[2].strip() if len(row) > 2 else ''
                                    w_platform = row[3].strip() if len(row) > 3 else ''
                                    ct_id_raw = row[4].strip() if len(row) > 4 else ''
                                    pub_time = row[5].strip() if len(row) > 5 else ''
                                    w_creator = row[6].strip() if len(row) > 6 else ''
                                    w_signal = row[7].strip() if len(row) > 7 else ''
                                    w_conclusion = row[8].strip() if len(row) > 8 else ''

                                    task_id = int(task_id_raw) if task_id_raw.isdigit() else None
                                    ct_id = int(ct_id_raw) if ct_id_raw.isdigit() else None

                                    # 如果没有 task_id 但有账号名，尝试匹配该账号最近的任务
                                    if not task_id and acc_name:
                                        acc_id = acc_map.get(acc_name.lower())
                                        if acc_id:
                                            conn = get_connection()
                                            cursor = conn.cursor()
                                            cursor.execute(
                                                "SELECT id FROM task_plans WHERE account_id = ? ORDER BY created_at DESC LIMIT 1",
                                                (acc_id,)
                                            )
                                            result = cursor.fetchone()
                                            conn.close()
                                            if result:
                                                task_id = result[0]

                                    if not task_id:
                                        fail2 += 1
                                        continue

                                    conn = get_connection()
                                    cursor = conn.cursor()
                                    cursor.execute('''
                                        INSERT INTO works (task_id, work_title, content_type_id, publish_time,
                                                       diagnosis_signal, diagnosis_conclusion, creator)
                                        VALUES (?, ?, ?, ?, ?, ?, ?)
                                    ''', (task_id, w_title, ct_id, pub_time or None,
                                          w_signal or None, w_conclusion or None, w_creator))
                                    conn.commit()
                                    conn.close()
                                    success2 += 1
                                except Exception:
                                    fail2 += 1
                            st.success(f"✅ 导入完成：成功 {success2} 条，跳过 {skip2} 条，失败 {fail2} 条")
                            if fail2 > 0:
                                st.warning(f"失败 {fail2} 条：请检查任务ID是否存在、数据格式是否正确")
                            st.session_state['show_work_import'] = False
                            st.rerun()
                except Exception as e:
                    st.error(f"文件解析失败: {str(e)}")

    # ========== 视频库（按账号/时间排列，卡片网格布局） ==========
    if show_vid_gallery:
        st.divider()
        st.markdown("#### 🎬 视频库")
        conn_v = get_connection()
        cur_v = conn_v.cursor()
        cur_v.execute('''
            SELECT w.id, w.work_title, w.video_path, w.video_size,
                   a.account_name, a.platform, tp.plan_date, w.created_at
            FROM works w
            LEFT JOIN task_plans tp ON w.task_id = tp.id
            LEFT JOIN accounts a ON tp.account_id = a.id
            WHERE w.video_path IS NOT NULL AND w.video_path != ''
            ORDER BY w.created_at DESC
        ''')
        vid_rows = cur_v.fetchall()
        conn_v.close()

        if not vid_rows:
            st.info("🎬 暂无视频作品，可在上方「视频批量导入」上传视频")
        else:
            st.caption(f"共 {len(vid_rows)} 条视频作品")

            # 构造视频列表
            all_videos = []
            for vr in vid_rows:
                date_key = (vr[7] or '')[:10] or '未知日期'
                size_mb = (vr[3] or 0) / (1024 * 1024)
                all_videos.append({
                    'id': vr[0], 'title': vr[1] or '未命名',
                    'video_path': vr[2], 'video_size': vr[3] or 0,
                    'size_mb': size_mb,
                    'acc_name': vr[4] or '未分配',
                    'platform': vr[5] or '',
                    'plan_date': vr[6] or '',
                    'created_at': vr[7] or '',
                    'date_key': date_key,
                    'date_short': date_key[5:] if date_key != '未知日期' else date_key,
                })

            # 按账号分组，每组展示一行分类标题 + 4列卡片网格
            by_account = {}
            for v in all_videos:
                key = v['acc_name']
                if key not in by_account:
                    by_account[key] = []
                by_account[key].append(v)

            NUM_COLS = 4
            for acc_name, vlist in by_account.items():
                st.markdown(
                    f'<div style="padding:6px 0 2px 0;">'
                    f'<span style="font-weight:700;color:#1565c0;">👤 {acc_name}</span>'
                    f'<span style="color:#888;margin-left:8px;font-size:0.85em;">{len(vlist)} 条</span>'
                    f'</div>', unsafe_allow_html=True)

                # 按账号的视频列表，每行 NUM_COLS 张卡片
                for row_start in range(0, len(vlist), NUM_COLS):
                    row_videos = vlist[row_start:row_start + NUM_COLS]
                    cols = st.columns(len(row_videos), gap='small')
                    for i, v in enumerate(row_videos):
                        with cols[i]:
                            full_path = get_video_full_path(v['video_path'])
                            exists = full_path and os.path.exists(full_path)
                            # 卡片容器
                            try:
                                if exists:
                                    with open(full_path, 'rb') as vf:
                                        vbytes = vf.read()
                                    st.video(vbytes)
                                    dl_name = os.path.basename(full_path)
                                    st.download_button(
                                        "⬇️ 下载",
                                        data=vbytes,
                                        file_name=dl_name,
                                        mime="video/mp4",
                                        key=f"dl_gallery_{v['id']}",
                                        use_container_width=True
                                    )
                                else:
                                    st.warning("⚠️ 文件不存在")
                            except Exception as e:
                                st.error(f"加载失败: {e}")

                            # 卡片底部信息（标题 / 账号 / 大小 / 日期）—— 同一行紧凑展示
                            st.markdown(
                                f'<div style="padding:4px 2px 8px 2px;line-height:1.35;">'
                                f'<div style="font-weight:600;font-size:0.92em;margin-bottom:3px;">{v["title"]}</div>'
                                f'<div style="display:flex;flex-wrap:wrap;gap:4px 10px;color:#888;font-size:0.8em;">'
                                f'<span>👤 {v["acc_name"]}</span>'
                                f'<span>📦 {v["size_mb"]:.2f}MB</span>'
                                f'<span>📅 {v["date_short"]}</span>'
                                f'</div>'
                                f'</div>', unsafe_allow_html=True)
                st.divider()

    st.markdown("---")

    # ========== 高级筛选系统（多维度快速查找） ==========
    today = date.today()
    active_filters = []
    if st.session_state.get('wl_search'):
        active_filters.append('关键词')
    if st.session_state.get('wl_filter_plat'):
        active_filters.append('平台')
    if st.session_state.get('wl_filter_acc'):
        active_filters.append('账号')
    if st.session_state.get('wl_filter_ct'):
        active_filters.append('分类')
    if st.session_state.get('wl_date_start') or st.session_state.get('wl_date_end'):
        active_filters.append('日期')
    if st.session_state.get('wl_filter_signal'):
        active_filters.append('状态')
    if st.session_state.get('wl_filter_video') == 'yes':
        active_filters.append('有视频')

    filter_expander_label = f"🔎 高级筛选（已启用 {len(active_filters)} 项：{'、'.join(active_filters)}）" if active_filters else "🔎 高级筛选"

    with st.expander(filter_expander_label, expanded=len(active_filters) > 0):
        af1, af2, af3 = st.columns(3)
        with af1:
            wl_search = st.text_input("关键词", key="wl_search", placeholder="搜索作品名...")
        with af2:
            wl_filter_plat = st.selectbox("平台", [''] + list(all_platforms.keys()),
                format_func=lambda x: "全部平台" if not x else all_platforms.get(x, x), key="wl_filter_plat")
        with af3:
            acc_options = [(0, '全部账号')] + [(a['id'], a['account_name']) for a in accounts]
            wl_filter_acc = st.selectbox("账号", [o[0] for o in acc_options],
                format_func=lambda x: dict(acc_options).get(x, str(x)), key="wl_filter_acc")

        bf1, bf2, bf3 = st.columns(3)
        with bf1:
            # 分类（作品类型）：随平台联动
            _ct_list = config_mgr.get_content_types(wl_filter_plat) if wl_filter_plat else config_mgr.get_content_types()
            ct_opts = {0: '全部分类'}
            for _ct in _ct_list:
                ct_opts[_ct['id']] = _ct['type_name']
            wl_filter_ct = st.selectbox("分类（作品类型）", list(ct_opts.keys()),
                format_func=lambda x: ct_opts.get(x, str(x)), key="wl_filter_ct")
        with bf2:
            wl_date_start = st.date_input("创建日期 从", value=st.session_state.get('wl_date_start', today - timedelta(days=30)),
                                          key="wl_date_start")
        with bf3:
            wl_date_end = st.date_input("至", value=st.session_state.get('wl_date_end', today),
                                        key="wl_date_end")

        cf1, cf2, cf3 = st.columns([1, 1, 2])
        with cf1:
            wl_filter_signal = st.selectbox("状态（诊断信号）", ['', 'underperform', 'normal', 'exceed', 'anomaly'],
                format_func=lambda x: {'': '全部状态', 'underperform': '🔴 不佳', 'normal': '🟢 正常',
                                       'exceed': '🚀 超额', 'anomaly': '🟡 异常'}.get(x, x),
                key="wl_filter_signal")
        with cf2:
            wl_filter_video = st.selectbox("视频", ['all', 'yes'],
                format_func=lambda x: {'all': '全部作品', 'yes': '🎬 仅看有视频'}.get(x, x),
                key="wl_filter_video")
        with cf3:
            st.caption(" ")
            if st.button("🧹 清除全部筛选", key="wl_clear_filters", use_container_width=True):
                for k in ['wl_search', 'wl_filter_plat', 'wl_filter_ct', 'wl_filter_signal']:
                    st.session_state.pop(k, None)
                st.session_state['wl_filter_acc'] = 0
                st.session_state['wl_filter_video'] = 'all'
                st.session_state['wl_date_start'] = today - timedelta(days=30)
                st.session_state['wl_date_end'] = today
                st.rerun()

    # 查询作品（JOIN获取账号、类型、选题信息，包含视频字段）
    conn = get_connection()
    cursor = conn.cursor()
    query = '''
        SELECT w.id, w.work_title, w.publish_time, w.diagnosis_signal,
               w.diagnosis_conclusion, w.diagnosis_reason, w.diagnosis_action,
               w.diagnosed_at, w.created_at, w.creator,
               tp.task_name, tp.account_id, a.platform,
               a.account_name, ct.type_name,
               tp.plan_date,
               w.video_path, w.video_size,
               w.topic_id, top.title AS topic_title
        FROM works w
        LEFT JOIN task_plans tp ON w.task_id = tp.id
        LEFT JOIN accounts a ON tp.account_id = a.id
        LEFT JOIN content_types ct ON w.content_type_id = ct.id
        LEFT JOIN topics top ON w.topic_id = top.id
        WHERE 1=1
    '''
    params = []
    if st.session_state.get('wl_search'):
        query += " AND w.work_title LIKE ?"
        params.append(f"%{st.session_state['wl_search']}%")
    if st.session_state.get('wl_filter_plat'):
        query += " AND a.platform = ?"
        params.append(st.session_state['wl_filter_plat'])
    if st.session_state.get('wl_filter_acc'):
        query += " AND tp.account_id = ?"
        params.append(st.session_state['wl_filter_acc'])
    if st.session_state.get('wl_filter_ct'):
        query += " AND w.content_type_id = ?"
        params.append(st.session_state['wl_filter_ct'])
    if st.session_state.get('wl_filter_signal'):
        query += " AND w.diagnosis_signal = ?"
        params.append(st.session_state['wl_filter_signal'])
    if st.session_state.get('wl_filter_video') == 'yes':
        query += " AND w.video_path IS NOT NULL AND w.video_path != ''"
    # 日期范围（优先按任务计划日期，无则按作品创建日期）
    try:
        _ds = st.session_state.get('wl_date_start')
        _de = st.session_state.get('wl_date_end')
        if _ds and _de:
            query += " AND COALESCE(tp.plan_date, substr(w.created_at, 1, 10)) BETWEEN ? AND ?"
            params.append(_ds.strftime('%Y-%m-%d') if hasattr(_ds, 'strftime') else str(_ds))
            params.append(_de.strftime('%Y-%m-%d') if hasattr(_de, 'strftime') else str(_de))
    except Exception:
        pass
    query += " ORDER BY w.created_at DESC LIMIT 300"
    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()

    works_list = []
    for row in rows:
        works_list.append({
            'id': row[0], 'work_title': row[1], 'publish_time': row[2] or '',
            'signal': row[3] or '', 'conclusion': row[4] or '', 'reason': row[5] or '',
            'action': row[6] or '', 'diagnosed_at': row[7] or '', 'created_at': row[8],
            'creator': row[9] or '', 'task_name': row[10] or '', 'account_id': row[11],
            'platform': row[12] or '', 'account_name': row[13] or '未分配',
            'content_type': row[14] or '', 'plan_date': row[15] or '',
            'video_path': row[16] if len(row) > 16 else '',
            'video_size': row[17] if len(row) > 17 else 0,
            'topic_id': row[18] if len(row) > 18 else None,
            'topic_title': row[19] if len(row) > 19 else '',
        })

    # ========== 批量操作栏 ==========
    selected_ids = [w['id'] for w in works_list if st.session_state.get(f"wl_check_{w['id']}", False)]
    sel1, sel2, sel3, sel4 = st.columns([1, 1, 2, 3])
    with sel1:
        if works_list and st.button("☑️ 全选", key="wl_sel_all", use_container_width=True):
            for w in works_list:
                st.session_state[f"wl_check_{w['id']}"] = True
            st.rerun()
    with sel2:
        if works_list and st.button("⬜ 清空", key="wl_sel_none", use_container_width=True):
            for w in works_list:
                st.session_state[f"wl_check_{w['id']}"] = False
            st.rerun()
    with sel3:
        if selected_ids:
            if st.button(f"🗑️ 批量删除 ({len(selected_ids)})", key="wl_batch_del_btn",
                         type="primary", use_container_width=True):
                modal_confirm(
                    "wl_batch_del_conf", "批量删除作品",
                    f"确定要删除选中的 **{len(selected_ids)}** 条作品吗？\n\n"
                    f"关联的视频文件将一并删除，此操作不可撤销！",
                    confirm_label="批量删除", danger=True,
                    on_confirm=lambda ids=list(selected_ids): _do_batch_delete_works(ids)
                )
    with sel4:
        st.caption(f"共 {len(works_list)} 条作品记录"
                   f"{'（最多显示300条）' if len(works_list) >= 300 else ''}"
                   + (f"，已选择 {len(selected_ids)} 条" if selected_ids else ""))

    st.markdown("---")

    if not works_list:
        st.info("📭 暂无符合条件的作品记录，可调整筛选条件或在「任务规划」中添加作品")
        return

    # 作品列表
    signal_map = {
        'underperform': ('🔴 数据不佳', '#e53935'),
        'normal': ('🟢 表现正常', '#43a047'),
        'exceed': ('🚀 超额完成', '#7b1fa2'),
        'anomaly': ('🟡 数据异常', '#fdd835'),
    }

    for i, w in enumerate(works_list):
        # 使用独立 container 包裹整条作品，避免 React DOM 冲突
        with st.container():
            wc0, wc1, wc2 = st.columns([0.5, 5.5, 1.2])
            with wc0:
                st.checkbox("选择", key=f"wl_check_{w['id']}", label_visibility="collapsed")
            with wc1:
                signal_html = ""
                if w['signal']:
                    sig_label, sig_color = signal_map.get(w['signal'], (w['signal'], '#888'))
                    signal_html = f'<span style="background:{sig_color};color:white;padding:2px 8px;border-radius:8px;font-size:0.8em;">{sig_label}</span>'

                topic_html = ""
                if w['topic_title']:
                    topic_html = (f' <span style="background:#e3f2fd;color:#1565c0;padding:2px 8px;'
                                  f'border-radius:8px;font-size:0.8em;">💡 {html_mod.escape(str(w["topic_title"][:20]))}</span>')

                plat_label = all_platforms.get(w['platform'], w['platform'] or '未知')
                ct_info = f" | 📝 {w['content_type']}" if w['content_type'] else ""
                creator_info = f" | ✍️ {w['creator']}" if w['creator'] else ""
                date_info = f" | 📅 {w['plan_date']}" if w['plan_date'] else f" | 📅 {str(w['created_at'])[:10]}"
                video_info = ""
                if w['video_path']:
                    size_mb = w['video_size'] / (1024 * 1024) if w['video_size'] else 0
                    video_info = f' | 🎬 {size_mb:.2f}MB'

                st.markdown(
                    f'<div style="padding:6px 0;">'
                    f'<span style="font-size:1.05em;font-weight:600;">{i+1}. {html_mod.escape(str(w["work_title"]))}</span>'
                    f' {signal_html}{topic_html}'
                    f' <span style="font-size:0.85em;color:#888;">👤 {w["account_name"]} | 📌 {plat_label}{ct_info}{date_info}{creator_info}{video_info}</span>'
                    f'</div>', unsafe_allow_html=True)
                if w['conclusion']:
                    st.caption(f"🔍 诊断结论: {w['conclusion'][:100]}{'...' if len(w['conclusion']) > 100 else ''}")

            with wc2:
                vbtn1, vbtn2 = st.columns(2)
                with vbtn1:
                    if w['conclusion']:
                        if st.button("📖", key=f"view_work_{w['id']}", help="查看诊断详情"):
                            st.session_state['view_work_id'] = w['id']
                            st.rerun()
                with vbtn2:
                    if st.button("🗑️", key=f"del_work_{w['id']}", help="删除作品"):
                        modal_confirm(
                            f"wl_del_conf_{w['id']}", "删除作品",
                            f"确定要删除作品「{w['work_title']}」吗？\n\n"
                            f"关联的视频文件将一并删除，此操作不可撤销！",
                            confirm_label="删除", danger=True,
                            on_confirm=lambda wid=w['id'], wt=w['work_title']: _do_delete_work(wid, wt)
                        )

            # 视频预览和下载（独立 container，避免与上方 unsafe HTML 冲突）
            if w['video_path']:
                with st.container():
                    full_vid_path = get_video_full_path(w['video_path'])
                    if full_vid_path and os.path.exists(full_vid_path):
                        with st.expander("🎬 视频预览 / 下载", expanded=False):
                            try:
                                with open(full_vid_path, 'rb') as vf:
                                    vid_bytes = vf.read()
                                st.video(vid_bytes)
                                dl_col1, dl_col2 = st.columns([1, 3])
                                with dl_col1:
                                    file_name = os.path.basename(full_vid_path)
                                    st.download_button(
                                        "⬇️ 下载视频",
                                        data=vid_bytes,
                                        file_name=file_name,
                                        mime="video/mp4",
                                        key=f"dl_work_vid_{w['id']}",
                                        use_container_width=True
                                    )
                                with dl_col2:
                                    st.caption(f"📂 文件路径: {w['video_path']}")
                            except Exception as e:
                                st.error(f"视频加载失败: {e}")
                    else:
                        st.warning("⚠️ 视频文件不存在，可能已被移动或删除")
        st.markdown("---")

    # 作品诊断详情
    view_wid = st.session_state.get('view_work_id')
    if view_wid:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT w.id, w.work_title, w.publish_time, w.diagnosis_signal, w.diagnosis_conclusion,
                   w.diagnosis_reason, w.diagnosis_action, w.diagnosed_at, w.created_at, w.creator,
                   a.account_name, ct.type_name, tp.task_name, tp.plan_date, top.title,
                   w.video_path, w.video_size
            FROM works w
            LEFT JOIN task_plans tp ON w.task_id = tp.id
            LEFT JOIN accounts a ON tp.account_id = a.id
            LEFT JOIN content_types ct ON w.content_type_id = ct.id
            LEFT JOIN topics top ON w.topic_id = top.id
            WHERE w.id = ?
        ''', (view_wid,))
        row = cursor.fetchone()
        conn.close()
        if row:
            with st.expander("📖 作品诊断详情", expanded=True):
                st.markdown(f"**作品名**: {row[1]}")
                st.markdown(f"**账号**: {row[10] or '未分配'}")
                st.markdown(f"**发布时间**: {row[2] or '未记录'}")
                st.markdown(f"**创建时间**: {row[8] or ''}")
                st.markdown(f"**所属任务**: {row[12] or ''}")
                if row[14]:
                    st.markdown(f"**关联选题**: 💡 {row[14]}")
                if row[3]:
                    st.markdown(f"**诊断信号**: {row[3]}")
                if row[4]:
                    st.markdown(f"**诊断结论**: {row[4]}")
                if row[5]:
                    st.markdown(f"**原因分析**: {row[5]}")
                if row[6]:
                    st.markdown(f"**行动建议**: {row[6]}")
                if row[7]:
                    st.markdown(f"**诊断时间**: {row[7]}")
                if st.button("❌ 关闭", key="close_work_view"):
                    st.session_state['view_work_id'] = None
                    st.rerun()


# ==================== 主入口 ====================

def main():
    st.sidebar.title("🧠 ODB 系统")

    # 应用延迟导航切换（在sidebar radio创建前执行）
    nav_target = st.session_state.pop('_nav_target', None)
    if nav_target:
        st.session_state['main_nav'] = nav_target

    page = st.sidebar.radio("导航", [
        "👥 账号管理", "📋 任务规划", "🔍 运营诊断", "💡 选题库", "📚 作品管理库", "📚 知识库", "💾 数据管理", "⚙️ 总配置"
    ], key="main_nav")

    st.sidebar.markdown("---")
    st.sidebar.markdown(f"📅 今日: {date.today().strftime('%Y-%m-%d')}")

    # ========== 后台任务指示器 ==========
    try:
        _bg = get_ai_service().list_background_tasks()
        _running = [t for t in _bg if t['status'] == 'running']
        if _running:
            with st.sidebar.container():
                st.markdown(f"⏳ **AI学习中** ({len(_running)} 个)")
                if st.button("📖 查看", key="sidebar_goto_learn", use_container_width=True):
                    st.session_state['main_nav'] = '📚 知识库'
                    st.rerun()
    except Exception:
        pass

    # ========== 开发工具：模块热重载 ==========
    with st.sidebar.expander("🛠️ 开发工具", expanded=False):
        st.caption("修改 .py 代码后无需重启 Streamlit，点击按钮即可热重载")
        if st.button("🔄 重载全部模块", key="sidebar_reload_all", use_container_width=True):
            reloaded, pyc_removed, failed = reload_project_modules()
            msg = f"✅ 重载完成：{reloaded}/{len(PROJECT_MODULES)} 个模块已刷新"
            if pyc_removed:
                msg += f"，清除 {pyc_removed} 个 .pyc 缓存"
            st.success(msg)
            if failed:
                st.warning("以下模块重载失败：\n" + "\n".join(failed))
            time.sleep(0.4)
            st.rerun()

        if st.button("🧹 仅清除 .pyc 缓存", key="sidebar_clear_pyc", use_container_width=True):
            cnt = clear_pycache()
            st.success(f"已清除 {cnt} 个 .pyc 文件（需要下一次 rerun 才生效）")
            time.sleep(0.4)
            st.rerun()

        if st.button("🔃 仅重新运行脚本（C）", key="sidebar_rerun_only", use_container_width=True):
            st.rerun()

    if page == "👥 账号管理":
        render_account_page()
    elif page == "📋 任务规划":
        render_task_page()
    elif page == "🔍 运营诊断":
        render_diagnosis_page()
    elif page == "💡 选题库":
        render_topic_library_page()
    elif page == "📚 作品管理库":
        render_work_library_page()
    elif page == "📚 知识库":
        render_knowledge_page()
    elif page == "💾 数据管理":
        render_data_page()
    elif page == "⚙️ 总配置":
        render_config_page()


if __name__ == "__main__":
    main()