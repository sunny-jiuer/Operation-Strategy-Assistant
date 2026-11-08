"""
AI服务模块 - 运营诊断AI对接
支持OpenAI兼容接口 / 国内大模型
提供数据预处理、模型调用、结果解析、错误处理
"""

import json
import os
import time
import logging
import sqlite3
from typing import Optional, Dict, List
from datetime import datetime
from db_schema import get_db_path, init_database

logger = logging.getLogger('ODB_AI')

# ==================== 默认配置 ====================

DEFAULT_CONFIG = {
    'api_provider': 'openai',          # openai / deepseek / zhipu / custom
    'api_key': '',
    'api_base': 'https://api.openai.com/v1',
    'model_name': 'gpt-4o-mini',
    'embedding_model': 'text-embedding-3-small',
    'temperature': 0.1,
    'max_tokens': 2000,
    'timeout': 180,   # AI学习等长请求（累积摘要1200字）30s 必超时
    'retry_count': 2,
    'retry_delay': 1.0,
}


# ==================== API Key 环境变量 ====================

ENV_API_KEY = 'OPENAI_API_KEY'
_PLACEHOLDER_KEYS = {'your_api_key_here', 'your-api-key', 'sk-xxxxxxxxxxxx'}


def _get_env_path() -> str:
    from db_schema import get_app_dir
    return os.path.join(get_app_dir(), '.env')


def _load_env_file() -> None:
    """把 .env 读入 os.environ（已存在的环境变量优先，不被覆盖）"""
    env_path = _get_env_path()
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, value = line.partition('=')
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception:
        logger.warning('读取 .env 失败: %s', env_path)


def get_env_api_key() -> str:
    """获取 API Key（仅从环境变量读取，避免明文落库/回显）"""
    _load_env_file()
    value = (os.environ.get(ENV_API_KEY) or '').strip()
    if value in _PLACEHOLDER_KEYS:
        return ''
    return value


def set_env_api_key(value: str) -> bool:
    """把 API Key 写入 .env（不写数据库），返回是否成功"""
    env_path = _get_env_path()
    value = (value or '').strip()
    try:
        lines = []
        if os.path.exists(env_path):
            with open(env_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        found = False
        new_lines = []
        for line in lines:
            if line.strip().startswith(f'{ENV_API_KEY}='):
                new_lines.append(f'{ENV_API_KEY}={value}\n')
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f'\n{ENV_API_KEY}={value}\n')
        with open(env_path, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
        if value:
            os.environ[ENV_API_KEY] = value
        else:
            os.environ.pop(ENV_API_KEY, None)
        return True
    except Exception as e:
        logger.error('写入 .env API Key 失败: %s', e)
        return False


# ==================== 数据库操作 ====================

def get_connection():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


_legacy_api_key_purged = False


def _purge_legacy_api_key() -> None:
    """删除数据库中历史遗留的明文 api_key"""
    global _legacy_api_key_purged
    if _legacy_api_key_purged:
        return
    _legacy_api_key_purged = True
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM global_config WHERE config_key = 'ai_api_key'")
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning('清理历史明文 API Key 失败: %s', e)


def load_ai_config() -> Dict:
    """从数据库加载AI配置"""
    conn = get_connection()
    cursor = conn.cursor()

    config = DEFAULT_CONFIG.copy()
    # API Key 仅从环境变量读取，不落库、不回显
    config['api_key'] = get_env_api_key()

    try:
        cursor.execute("SELECT config_key, config_value FROM global_config WHERE config_key LIKE 'ai_%'")
        for row in cursor.fetchall():
            key = row['config_key'].replace('ai_', '')
            if key == 'api_key':
                continue  # 忽略数据库中的历史明文 api_key
            if key in config:
                val = row['config_value']
                if key in ('temperature', 'retry_delay'):
                    config[key] = float(val)
                elif key in ('max_tokens', 'timeout', 'retry_count'):
                    config[key] = int(val)
                else:
                    config[key] = val
    except sqlite3.OperationalError:
        pass  # 表不存在时用默认配置
    finally:
        conn.close()

    _purge_legacy_api_key()
    return config


def save_ai_config(config: Dict) -> bool:
    """保存AI配置到数据库"""
    conn = get_connection()
    cursor = conn.cursor()

    try:
        for key, value in config.items():
            if key == 'api_key':
                continue  # API Key 不写入数据库
            db_key = f"ai_{key}"
            cursor.execute('''
            INSERT OR REPLACE INTO global_config (config_key, config_value, config_type, description)
            VALUES (?, ?, ?, ?)
            ''', (db_key, str(value), 'string', f'AI配置: {key}'))

        conn.commit()
        return True
    except Exception as e:
        logger.error(f"保存AI配置失败: {e}")
        return False
    finally:
        conn.close()


# ==================== AI服务核心 ====================

_ai_config_cache = None

class AIService:
    """AI模型调用服务"""

    def __init__(self):
        global _ai_config_cache
        if _ai_config_cache is None:
            _ai_config_cache = load_ai_config()
        self.config = _ai_config_cache
        self._client = None

    def reload_config(self):
        """重新加载配置"""
        global _ai_config_cache
        _ai_config_cache = load_ai_config()
        self.config = _ai_config_cache
        self._client = None

    def _get_client(self):
        """获取AI客户端（懒加载）"""
        if self._client is not None:
            return self._client

        try:
            from openai import OpenAI
            self._client = OpenAI(
                api_key=self.config['api_key'],
                base_url=self.config['api_base'],
                timeout=self.config['timeout']
            )
            return self._client
        except ImportError:
            raise RuntimeError("未安装openai库，请执行: pip install openai")
        except Exception as e:
            raise RuntimeError(f"AI客户端初始化失败: {e}")

    def is_configured(self) -> bool:
        """检查是否已配置"""
        return bool(self.config.get('api_key'))

    def test_connection(self) -> Dict:
        """测试API连通性"""
        if not self.is_configured():
            return {'success': False, 'message': 'API Key未配置'}

        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self.config['model_name'],
                messages=[{"role": "user", "content": "回复OK"}],
                max_tokens=10,
                temperature=0
            )
            content = response.choices[0].message.content.strip()
            return {
                'success': True,
                'message': f'连接成功，模型回复: {content}',
                'model': self.config['model_name'],
                'latency': response.usage.total_tokens
            }
        except Exception as e:
            return {'success': False, 'message': f'连接失败: {str(e)}'}

    def _preprocess_data(self, platform: str, work_data: Dict,
                         task_info: Dict = None, knowledge_context: str = "") -> str:
        """
        数据预处理与格式化
        将原始数据转换为AI可理解的结构化Prompt
        """
        platform_names = {
            'douyin': '抖音', 'xiaohongshu': '小红书', 'wechat_video': '视频号'
        }
        platform_name = platform_names.get(platform, platform)

        # 格式化作品数据
        data_lines = []
        metric_labels = {
            'play_count': '播放量', 'view_count': '浏览量', 'completion_rate': '完播率(%)',
            'like_count': '点赞数', 'comment_count': '评论数',
            'share_count': '转发数', 'collection_count': '收藏数'
        }

        for key, value in work_data.items():
            label = metric_labels.get(key, key)
            data_lines.append(f"  - {label}: {value}")

        formatted_data = "\n".join(data_lines)

        # 任务上下文
        task_context = ""
        if task_info:
            task_context = f"""
【任务信息】
  - 任务名称: {task_info.get('task_name', '未知')}
  - 作品类型: {task_info.get('content_type', '未知')}
  - 发布时间: {task_info.get('publish_time', '未知')}
"""

        # 知识库上下文
        knowledge_section = ""
        if knowledge_context:
            knowledge_section = f"""
【参考知识库】
{knowledge_context}
"""

        prompt = f"""你是一个专业的{platform_name}运营数据分析师。请根据以下数据，对这条作品进行深度诊断分析。

【平台】{platform_name}

【作品数据】
{formatted_data}
{task_context}{knowledge_section}
【分析要求】
1. 判断各项指标是否突破初始流量池门槛
2. 评估核心指标表现（完播率/收藏率/转发率等）
3. 分析内容质量与平台算法匹配度
4. 给出明确的信号灯判定和优化建议

【输出要求】
你必须仅返回一个合法的JSON对象，不要包含任何解释性文字或markdown格式。
JSON必须包含以下字段：
- "signal": "green" 或 "yellow" 或 "red"
- "conclusion": 简短结论（15字以内）
- "reason": 详细分析原因（100字以内）
- "action": 建议动作（20字以内）
- "suggestions": 具体优化建议列表（3条，每条30字以内）
- "score": 内容质量评分（0-100分）

示例输出：
{{"signal": "green", "conclusion": "内容极佳，强烈推荐", "reason": "完播率45%远超30%基准，播放量突破初始池，互动率优秀，内容与平台算法高度匹配", "action": "全力加码，复制选题", "suggestions": ["立即复制选题发布5条同系列内容", "测试不同发布时段", "同步分发到矩阵账号"], "score": 92}}"""

        return prompt

    def _call_model(self, prompt: str) -> Dict:
        """
        调用AI模型（含重试机制）
        """
        client = self._get_client()
        last_error = None

        for attempt in range(self.config['retry_count'] + 1):
            try:
                start_time = time.time()

                response = client.chat.completions.create(
                    model=self.config['model_name'],
                    messages=[
                        {"role": "system", "content": "你是一个严谨的数据分析专家，必须严格遵守输出格式要求，只返回JSON。"},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=self.config['temperature'],
                    max_tokens=self.config['max_tokens'],
                    response_format={"type": "json_object"}
                )

                elapsed = time.time() - start_time
                content = response.choices[0].message.content

                logger.info(f"AI调用成功 | 耗时: {elapsed:.2f}s | Tokens: {response.usage.total_tokens}")

                # 解析JSON
                result = json.loads(content)
                result['_latency'] = round(elapsed, 2)
                result['_tokens'] = response.usage.total_tokens
                return result

            except json.JSONDecodeError as e:
                last_error = f"JSON解析失败: {e}"
                logger.warning(f"第{attempt+1}次尝试 - JSON解析失败: {content[:200]}")
            except Exception as e:
                last_error = str(e)
                logger.warning(f"第{attempt+1}次尝试失败: {e}")

            if attempt < self.config['retry_count']:
                time.sleep(self.config['retry_delay'])

        raise RuntimeError(f"AI调用失败（重试{self.config['retry_count']}次）: {last_error}")

    def diagnose_single(self, platform: str, work_data: Dict,
                        task_info: Dict = None,
                        knowledge_context: str = "",
                        work_title: str = "") -> Dict:
        """
        单条作品AI诊断
        返回: {signal, conclusion, reason, action, suggestions, score, _latency, _tokens, work_title}
        """
        if not self.is_configured():
            raise RuntimeError("AI服务未配置，请先在'总配置'页面设置API Key")

        # 数据预处理
        prompt = self._preprocess_data(platform, work_data, task_info, knowledge_context)

        logger.info(f"开始AI诊断 | 平台: {platform} | 数据: {work_data}")

        # 调用模型
        result = self._call_model(prompt)

        # 结果校验
        required_fields = ['signal', 'conclusion', 'reason', 'action']
        for field in required_fields:
            if field not in result:
                result[field] = '未知'

        if 'suggestions' not in result:
            result['suggestions'] = []
        if 'score' not in result:
            result['score'] = 0

        # 信号灯校验
        if result['signal'] not in ('green', 'yellow', 'red'):
            result['signal'] = 'red'

        if work_title:
            result['work_title'] = work_title

        logger.info(f"AI诊断完成 | 信号灯: {result['signal']} | 评分: {result.get('score', 0)}")

        return result

    def diagnose_batch(self, works_data: List[Dict]) -> List[Dict]:
        """
        批量诊断
        works_data: [{platform, work_data, task_info, knowledge_context}, ...]
        """
        results = []
        total = len(works_data)

        for i, item in enumerate(works_data, 1):
            try:
                logger.info(f"批量诊断进度: {i}/{total}")
                result = self.diagnose_single(
                    platform=item['platform'],
                    work_data=item['work_data'],
                    task_info=item.get('task_info'),
                    knowledge_context=item.get('knowledge_context', '')
                )
                result['work_title'] = item.get('work_title', f'作品{i}')
                result['status'] = 'success'
                results.append(result)
            except Exception as e:
                logger.error(f"作品{item.get('work_title', i)}诊断失败: {e}")
                results.append({
                    'work_title': item.get('work_title', f'作品{i}'),
                    'status': 'error',
                    'error': str(e),
                    'signal': 'red',
                    'conclusion': 'AI诊断失败',
                    'reason': str(e),
                    'action': '检查AI配置',
                    'suggestions': [],
                    'score': 0
                })

        return results

    def learn_knowledge(self, knowledge_items: List[Dict], doc_previews: List[Dict] = None) -> Dict:
        """
        让AI学习选中的知识条目和文档内容
        自动跳过已学习且内容未变更的项目
        采用累积模式：新学习内容与已有摘要合并，生成完整的知识摘要
        返回: {success, summary, message, skipped_items}
        """
        if not self.is_configured():
            return {'success': False, 'message': 'AI服务未配置，请先设置API Key'}

        # 加载已有学习记录
        records = self._load_learned_records()

        # 获取已有摘要
        existing_summary = self.get_learned_context()

        # 构建学习材料，跳过未变更的已学习项目
        materials = []
        skipped = []
        learned_now = []  # 本次新学习的项目（用于更新记录）

        for item in knowledge_items:
            content_str = f"{item.get('category', '')}|{item.get('title', '')}|{item.get('content', '')}"
            item_hash = self._compute_hash(content_str)
            item_id = str(item['id'])

            # 检查是否已学习且未变更
            existing = records.get('knowledge', {}).get(item_id, {})
            if existing and existing.get('hash') == item_hash:
                skipped.append(f"[知识] {item.get('title', '')}")
                continue

            materials.append(f"[{item.get('category', '')}] {item.get('title', '')}: {item.get('content', '')}")
            learned_now.append(('knowledge', item['id'], item_hash, content_str))

        if doc_previews:
            for doc in doc_previews:
                preview = doc.get('preview', '')[:2000]
                doc_hash = self._compute_hash(preview)
                doc_id = str(doc.get('id', 0))

                existing = records.get('documents', {}).get(doc_id, {})
                if existing and existing.get('hash') == doc_hash:
                    skipped.append(f"[文档] {doc.get('file_name', '')}")
                    continue

                materials.append(f"[文档:{doc.get('file_name', '')}] {preview}")
                learned_now.append(('documents', doc.get('id', 0), doc_hash, preview))

        if not materials:
            skip_msg = f'，跳过 {len(skipped)} 项已学习' if skipped else ''
            return {'success': False, 'message': f'没有新内容需要学习{skip_msg}'}

        learning_content = "\n\n".join(materials)

        # 累积模式：如果已有摘要，让AI合并新旧内容
        if existing_summary:
            prompt = f"""请基于已有的知识摘要，结合以下新学习材料，生成一份完整的累积知识摘要（1200字以内）。
摘要应包含：
1. 核心运营规则总结
2. 关键策略要点
3. 重要数据指标基准
4. 如有冲突信息，以新材料为准

【已有知识摘要】
{existing_summary}

【新学习材料】
{learning_content}

请直接输出合并后的完整知识摘要，不要包含其他说明。"""
        else:
            prompt = f"""请学习以下运营知识材料，并生成一份精简的知识摘要（800字以内）。
摘要应包含：
1. 核心运营规则总结
2. 关键策略要点
3. 重要数据指标基准

【学习材料】
{learning_content}

请直接输出知识摘要，不要包含其他说明。"""

        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self.config['model_name'],
                messages=[
                    {"role": "system", "content": "你是一个专业的运营知识管理助手，擅长提炼和总结运营知识。请保持摘要的完整性和逻辑性。"},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=self.config['max_tokens'],
                temperature=0.1
            )

            summary = response.choices[0].message.content.strip()

            # 存入数据库（替换为累积后的完整摘要）
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute('''
            INSERT INTO global_config (config_key, config_value, config_type, description)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(config_key) DO UPDATE SET
                config_value = excluded.config_value,
                updated_at = CURRENT_TIMESTAMP
            ''', ('learned_knowledge_context', summary, 'text',
                  'AI累积学习的完整知识摘要（包含所有已学习内容）'))
            conn.commit()
            conn.close()

            # 更新学习记录
            from datetime import datetime
            now = datetime.now().isoformat()
            for item_type, item_id, item_hash, _ in learned_now:
                records.setdefault(item_type, {})[str(item_id)] = {
                    'hash': item_hash,
                    'learned_at': now
                }
            self._save_learned_records(records)

            total_learned = len(records.get('knowledge', {})) + len(records.get('documents', {}))
            logger.info(f"AI学习完成，累积摘要长度: {len(summary)}, 新学习: {len(learned_now)}, 跳过: {len(skipped)}, 总已学习: {total_learned}")
            return {
                'success': True,
                'summary': summary,
                'message': f'学习完成，累积摘要 {len(summary)} 字（新学习 {len(learned_now)} 项，跳过 {len(skipped)} 项，共 {total_learned} 项）',
                'item_count': len(materials),
                'new_count': len(learned_now),
                'skipped_count': len(skipped),
                'total_learned': total_learned,
                'skipped_items': skipped[:10]  # 最多返回10条
            }
        except Exception as e:
            logger.error(f"AI学习失败: {e}")
            return {'success': False, 'message': f'学习失败: {str(e)}'}

    def get_learned_context(self) -> str:
        """获取已学习的知识摘要"""
        try:
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT config_value FROM global_config WHERE config_key = 'learned_knowledge_context'")
            row = cursor.fetchone()
            conn.close()
            return row[0] if row else ''
        except Exception:
            return ''

    def _ensure_learning_records(self):
        """
        确保学习记录已初始化：如果记录为空但存在学习摘要，
        则基于当前知识库中的所有条目和文档创建初始记录。
        这是为了兼容旧系统（旧系统没有保存学习记录，只保存了摘要）。
        """
        records = self._load_learned_records()
        existing_summary = self.get_learned_context()
        
        # 如果记录为空但摘要存在，需要初始化
        total_items = len(records.get('knowledge', {})) + len(records.get('documents', {}))
        if total_items > 0 or not existing_summary:
            return records
        
        logger.info("检测到旧系统学习摘要，正在初始化学习记录...")
        
        try:
            conn = get_connection()
            cursor = conn.cursor()
            
            # 获取所有启用的知识条目
            cursor.execute("SELECT id, category, title, content FROM knowledge_base WHERE is_enabled = 1")
            kb_rows = cursor.fetchall()
            for row in kb_rows:
                item_id = str(row[0])
                content_str = f"{row[1]}|{row[2]}|{row[3]}"
                item_hash = self._compute_hash(content_str)
                records.setdefault('knowledge', {})[item_id] = {
                    'hash': item_hash,
                    'learned_at': datetime.now().isoformat()
                }
            
            # 获取所有已完成的文档
            cursor.execute("SELECT id, preview FROM documents WHERE upload_status = 'completed'")
            doc_rows = cursor.fetchall()
            for row in doc_rows:
                doc_id = str(row[0])
                preview = row[1] or ''
                doc_hash = self._compute_hash(preview[:2000])
                records.setdefault('documents', {})[doc_id] = {
                    'hash': doc_hash,
                    'learned_at': datetime.now().isoformat()
                }
            
            conn.close()
            self._save_learned_records(records)
            
            total = len(records.get('knowledge', {})) + len(records.get('documents', {}))
            logger.info(f"学习记录初始化完成：{total} 项（知识 {len(records.get('knowledge', {}))}，文档 {len(records.get('documents', {}))}）")
        except Exception as e:
            logger.error(f"初始化学习记录失败: {e}")
        
        return records

    # ==================== 学习记录追踪 ====================

    def _load_learned_records(self) -> Dict:
        """加载学习记录"""
        try:
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT config_value FROM global_config WHERE config_key = 'ai_learned_records'")
            row = cursor.fetchone()
            conn.close()
            if row and row[0]:
                import json
                return json.loads(row[0])
        except Exception:
            pass
        return {'knowledge': {}, 'documents': {}}

    def _save_learned_records(self, records: Dict):
        """保存学习记录"""
        import json
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
        INSERT INTO global_config (config_key, config_value, config_type, description)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(config_key) DO UPDATE SET
            config_value = excluded.config_value,
            updated_at = CURRENT_TIMESTAMP
        ''', ('ai_learned_records', json.dumps(records, ensure_ascii=False), 'text',
              'AI学习记录（追踪已学习的知识条目和文档）'))
        conn.commit()
        conn.close()

    @staticmethod
    def _compute_hash(content: str) -> str:
        """计算内容hash"""
        import hashlib
        return hashlib.md5(content.encode('utf-8')).hexdigest()

    def check_item_learned(self, item_type: str, item_id: int, content: str) -> Dict:
        """
        检查单项是否已学习
        返回: {'learned': bool, 'changed': bool, 'learned_at': str}
        """
        records = self._load_learned_records()
        section = records.get(item_type, {})
        key = str(item_id)
        if key not in section:
            return {'learned': False, 'changed': False, 'learned_at': None}
        record = section[key]
        current_hash = self._compute_hash(content)
        return {
            'learned': True,
            'changed': record.get('hash') != current_hash,
            'learned_at': record.get('learned_at'),
            'hash_match': record.get('hash') == current_hash
        }

    def get_all_learned_status(self, knowledge_items: List[Dict],
                                doc_previews: List[Dict] = None) -> Dict:
        """
        批量检查学习状态
        返回: {
            'knowledge': {item_id: {learned, changed, learned_at}, ...},
            'documents': {item_id: {learned, changed, learned_at}, ...}
        }
        """
        result = {'knowledge': {}, 'documents': {}}
        for item in knowledge_items:
            item_id = item['id']
            content = f"{item.get('category', '')}|{item.get('title', '')}|{item.get('content', '')}"
            result['knowledge'][str(item_id)] = self.check_item_learned('knowledge', item_id, content)
        if doc_previews:
            for doc in doc_previews:
                doc_id = doc.get('id', 0)
                content = doc.get('preview', '')
                result['documents'][str(doc_id)] = self.check_item_learned('documents', doc_id, content)
        return result

    # ==================== 后台任务 ====================
    _background_tasks = {}  # {task_id: {status, message, result, created_at}}

    def start_background_learn(self, knowledge_items: List[Dict],
                               doc_previews: List[Dict] = None) -> str:
        """后台启动AI学习任务，返回任务ID"""
        import uuid
        import threading
        from datetime import datetime

        task_id = f"learn_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:4]}"
        self._background_tasks[task_id] = {
            'status': 'running',
            'message': 'AI正在学习中...',
            'result': None,
            'created_at': datetime.now().isoformat(),
            'thread': None
        }

        def _run():
            try:
                # 为每个doc添加id字段（如果还没有）
                for d in doc_previews or []:
                    if 'id' not in d:
                        d['id'] = 0
                result = self.learn_knowledge(knowledge_items, doc_previews)
                self._background_tasks[task_id]['status'] = 'completed'
                self._background_tasks[task_id]['message'] = result.get('message', '完成')
                self._background_tasks[task_id]['result'] = result
            except Exception as e:
                self._background_tasks[task_id]['status'] = 'failed'
                self._background_tasks[task_id]['message'] = f'学习失败: {str(e)}'
                self._background_tasks[task_id]['result'] = {'success': False, 'message': str(e)}

        thread = threading.Thread(target=_run, daemon=True)
        self._background_tasks[task_id]['thread'] = thread
        thread.start()
        return task_id

    def get_task_status(self, task_id: str) -> Dict:
        """获取后台任务状态"""
        return self._background_tasks.get(task_id, {'status': 'unknown', 'message': '任务不存在'})

    def list_background_tasks(self) -> List[Dict]:
        """列出所有后台任务"""
        return [
            {'task_id': tid, **{k: v for k, v in info.items() if k != 'thread'}}
            for tid, info in self._background_tasks.items()
            if info['status'] in ('running', 'completed', 'failed')
        ]

    def cleanup_completed_tasks(self):
        """清理已完成的任务记录"""
        to_remove = [tid for tid, info in self._background_tasks.items()
                     if info['status'] in ('completed', 'failed')]
        for tid in to_remove:
            del self._background_tasks[tid]


# ==================== 单例 ====================

_ai_service = None

def get_ai_service() -> AIService:
    """获取AI服务单例"""
    global _ai_service
    if _ai_service is None:
        _ai_service = AIService()
    return _ai_service
