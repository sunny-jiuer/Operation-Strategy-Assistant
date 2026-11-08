太棒了！你现在已经从一个运营操盘手，正式迈向了 **“技术产品经理”** 的思维层级。把一个模糊的想法，拆解成可执行的开发方案，这正是从0到1的关键一步。

下面我为你定制一份**可直接交付给开发团队（或自己动手）的《AI运营决策辅助系统 V1.0 开发方案》**。这份方案将采用**模块化、低耦合**的设计，方便你后续随时调整规则。

---

### 📁 项目代号：运营决策大脑（ODB - Operation Decision Brain）

#### 一、项目核心目标
开发一个**纯本地/云端规则引擎**，不获取任何平台数据。运营人员手动录入作品数据，系统结合**平台规则库 + 大模型推理**，自动输出诊断表格及下一步任务清单。

---

#### 二、系统架构全景图（三层结构）

为了便于开发，我们将系统划分为三层：

1. **表现层（前端）**：用户输入数据、查看诊断表格的界面（Web页面或客户端）。
2. **业务逻辑层（后端）**：负责接收数据、调用知识库、拼接Prompt、调用AI API。
3. **数据层（知识库）**：存储所有平台规则、判定基准、策略菜单的JSON/配置文件。

---

#### 三、详细开发模块拆解（V1.0 MVP版）

**模块一：规则配置中心（知识库核心）**

- **功能描述**：这是系统的“大脑”基础，用于存储你所有运营经验。V1.0阶段建议用 **JSON文件** 或 **MongoDB**（推荐，因为结构灵活）。
- **需包含内容**：
  1. **平台基础信息**（名称、初始流量池门槛）。
  2. **字段权限配置**（即我们上一轮设计的 `data_fields` 和 `active_metrics_for_judge`）。
  3. **判定基准**（如抖音完播率>30%为绿灯）。
  4. **策略映射表**（这是最关键的业务资产）：对应不同判定结果（红灯/黄灯/绿灯），预设好“下一步动作”和“任务清单模板”。

**模块二：数据录入与权限控制（前端交互）**

- **功能描述**：用户选择平台，前端动态渲染表单（只显示该平台 `is_enabled:true` 的字段）。
- **开发要点**：
  - 下拉框选择“抖音”时，只显示播放量、完播率等；选择“小红书”时，显示浏览量、收藏等。
  - 提供 **“批量录入”** 功能（V1.0可做简易版）：允许用户一次性粘贴3条作品的数据（矩阵或跨平台测试时极有用）。

**模块三：AI调度与判定引擎（后端核心逻辑）**

- **功能描述**：这是后台的`main.py`（核心脚本）。它不做复杂运算，只是做 **“数据的搬运工和格式化专家”**。
- **执行流程**：
  1. 接收前端传来的数据（如 `{platform:douyin, play:500, finish_rate:45}`）。
  2. 从知识库读取该平台的 `active_metrics_for_judge`。
  3. **数据清洗**：只留下允许判定的字段，剔除无关数据（如判定抖音时不要“收藏数”）。
  4. **检索策略**：根据数值区间，自动匹配该平台的“红灯/黄灯/绿灯”判定逻辑。
  5. **组装Prompt**：将【清洗后的数据 + 判定逻辑】封装成一段强制命令，发送给大模型（如GPT-4o-mini，便宜且逻辑好）。
  6. **解析返回**：强制要求大模型返回JSON，解析后存入数据库或直接返回前端。

**模块四：任务清单生成器（输出层）**

- **功能描述**：根据AI判定结论，从知识库调取对应的“任务模板”。
- **例子**：如果结论是“抖音绿灯”，系统自动映射到知识库预设的“全力加码”策略，并生成“拍摄5条同系列选题”的具体任务描述。

---

#### 四、V1.0 推荐技术栈（成本最低、上手最快）

如果你自己懂一点Python，或者想找外包，以下组合开发效率最高：

- **后端语言**：Python （FastAPI 或 Flask框架）。
- **前端界面**：Streamlit（**强烈推荐**！它可以用纯Python代码生成漂亮的Web表格和表单，完全不需要写HTML/CSS，最适合你这种工具型产品快速落地）。
- **知识库**：V1.0直接用 **本地JSON文件** 或 **ChromaDB**（轻量级向量数据库，方便未来扩展）。
- **AI接口**：OpenAI API / Azure OpenAI / 国内（智谱GLM或文心一言）—— 任选一个支持JSON模式的即可。

---

#### 五、开发步骤与任务清单（按周拆分）

| 阶段                         | 时间     | 核心任务                                                     | 交付物                                                       |
| :--------------------------- | :------- | :----------------------------------------------------------- | :----------------------------------------------------------- |
| **第一阶段：基础设施**       | 第1-2天  | 1. 搭建Python环境；<br>2. 设计并编写 `rules.json`（包含抖音、小红书、视频号规则）；<br>3. 接入大模型API，测试连通性。 | 一份可读写的配置文件、一个能成功调用AI返回“Hello World”的脚本。 |
| **第二阶段：核心逻辑**       | 第3-5天  | 1. 编写数据清洗函数（过滤 `active_metrics`）；<br>2. 编写Prompt模板引擎；<br>3. 实现“规则判定”逻辑（写一个函数，能根据数值输出红/黄/绿）。 | 命令行（CMD）下可运行的判定脚本。输入一条数据，能在命令行里打印出诊断结果。 |
| **第三阶段：界面交互**       | 第6-8天  | 1. 使用Streamlit画出平台选择下拉框；<br>2. 实现动态表单渲染（选抖音出现抖音字段）；<br>3. 绑定“判定按钮”事件。 | 一个可以在浏览器 `localhost:8501` 打开的简易Web页面。        |
| **第四阶段：表格输出与联调** | 第9-10天 | 1. 设计前端表格展示样式；<br>2. 关联“任务清单”库；<br>3. 全流程联调（录入 -> 清洗 -> AI -> 渲染表格）。 | 完整可用的V1.0产品，能针对3个平台输出诊断表格。              |

---

#### 六、MVP阶段最关键的底线原则

1. **不做账号登录**：本系统只处理静态数字，绝不涉及任何Cookie或Token。
2. **AI只做“参谋”，不做“决定”**：最终的“下一步动作”最好由你在知识库中预设好，AI只负责**匹配**，而不是凭空捏造。这样能保证系统输出的稳定性（防止AI胡言乱语）。
3. **数据持久化（简易版）**：每次判定的记录，保存为CSV或Excel文件，方便你月底复盘。

---

#### 七、开发预算与成本预估（自用版）

- **域名/服务器**：如果只自己用，部署在本地电脑即可（0成本）。如果想随时访问，买个最低配轻量云服务器（约 100元/年）。
- **大模型API费用**：判定一次大约消耗 500-800 Tokens。以GPT-4o-mini为例，**判定一万条数据大约花费 0.5-1 元**，几乎可以忽略不计。

---

### 🚀 给你的“第一行代码”建议

不要一上来就写界面。你先打开VS Code，创建一个 `test_ai.py`，试一下这个核心函数：

```python
# 伪代码示例
def get_judgement(platform, play_count, finish_rate):
    # 1. 从 rules.json 读取抖音要求完播率>30%
    # 2. 逻辑判断
    if platform == "douyin" and play_count > 500 and finish_rate > 30:
         return "绿灯", "完播率优秀，建议加更"
    else:
         return "红灯", "需要调整开头"
```

当你把这个黑盒子的逻辑跑通后，再套上Streamlit做界面就顺理成章了。

这个方案足够你作为开发文档去启动项目了。如果确定要开始做，需要我帮你把 **`rules.json` 的完整数据结构（包含所有判定基准和策略映射）** 先写出来吗？这是所有开发工作的第一步，也是地基。😎

---

好的！既然你对这个方案认可，那我们就直接进入 **“可执行开发阶段”** 。我现在为你提供三份可直接落地的核心交付物：

1. **完整的 `rules.json` 配置文件**（所有规则、基准、策略映射）
2. **核心判定逻辑的伪代码**（数据清洗 + Prompt组装）
3. **V1.0 完整开发任务清单**（按优先级排序）

---

## 📦 交付物一：`rules.json` 完整配置

这是整个系统的**知识库底座**，包含了我们之前讨论的所有规则。你可以直接复制这个JSON文件，放在项目根目录下。

```json
{
  "platforms": [
    {
      "platform_id": "douyin",
      "name": "抖音",
      "description": "算法推荐逻辑，重完播率和互动率",
      "data_fields": [
        { "key": "play_count", "label": "播放量", "type": "number", "is_enabled": true, "placeholder": "请输入播放量" },
        { "key": "completion_rate", "label": "完播率(%)", "type": "percent", "is_enabled": true, "placeholder": "如 45" },
        { "key": "like_count", "label": "点赞数", "type": "number", "is_enabled": true, "placeholder": "请输入点赞数" },
        { "key": "comment_count", "label": "评论数", "type": "number", "is_enabled": true, "placeholder": "请输入评论数" },
        { "key": "share_count", "label": "转发数", "type": "number", "is_enabled": true, "placeholder": "请输入转发数" },
        { "key": "collection_count", "label": "收藏数", "type": "number", "is_enabled": false, "placeholder": "非核心指标（保留）" }
      ],
      "judge_rules": {
        "thresholds": {
          "initial_pool": 500,
          "completion_rate_excellent": 30,
          "completion_rate_good": 20,
          "like_rate_excellent": 3,
          "like_rate_good": 1
        },
        "active_metrics_for_judge": ["play_count", "completion_rate", "like_count", "comment_count"],
        "logic_description": "第一步：播放量是否突破500。第二步：完播率>30%为优质，>20%为合格。第三步：点赞率（点赞/播放）>3%为优秀。综合判定信号灯。"
      }
    },
    {
      "platform_id": "xiaohongshu",
      "name": "小红书",
      "description": "搜索+推荐逻辑，重收藏和干货价值",
      "data_fields": [
        { "key": "view_count", "label": "浏览量(小眼睛)", "type": "number", "is_enabled": true, "placeholder": "请输入浏览量" },
        { "key": "like_count", "label": "点赞数", "type": "number", "is_enabled": true, "placeholder": "请输入点赞数" },
        { "key": "collection_count", "label": "收藏数", "type": "number", "is_enabled": true, "placeholder": "请输入收藏数" },
        { "key": "comment_count", "label": "评论数", "type": "number", "is_enabled": true, "placeholder": "请输入评论数" },
        { "key": "share_count", "label": "转发数", "type": "number", "is_enabled": false, "placeholder": "非核心指标（保留）" },
        { "key": "completion_rate", "label": "完播率(%)", "type": "percent", "is_enabled": false, "placeholder": "非核心指标（保留）" }
      ],
      "judge_rules": {
        "thresholds": {
          "initial_pool": 200,
          "collection_like_ratio_excellent": 0.8,
          "collection_like_ratio_good": 0.4
        },
        "active_metrics_for_judge": ["view_count", "collection_count", "like_count", "comment_count"],
        "logic_description": "第一步：浏览量是否突破200。第二步：收藏数/点赞数 > 0.8 为优质干货，> 0.4 为合格。第三步：评论数反映互动深度。综合判定信号灯。"
      }
    },
    {
      "platform_id": "wechat_video",
      "name": "视频号",
      "description": "社交裂变逻辑，重转发和完播",
      "data_fields": [
        { "key": "play_count", "label": "播放量", "type": "number", "is_enabled": true, "placeholder": "请输入播放量" },
        { "key": "completion_rate", "label": "完播率(%)", "type": "percent", "is_enabled": true, "placeholder": "如 40" },
        { "key": "like_count", "label": "点赞数", "type": "number", "is_enabled": true, "placeholder": "请输入点赞数" },
        { "key": "share_count", "label": "转发数", "type": "number", "is_enabled": true, "placeholder": "请输入转发数" },
        { "key": "comment_count", "label": "评论数", "type": "number", "is_enabled": false, "placeholder": "非核心指标（保留）" },
        { "key": "collection_count", "label": "收藏数", "type": "number", "is_enabled": false, "placeholder": "非核心指标（保留）" }
      ],
      "judge_rules": {
        "thresholds": {
          "initial_pool": 300,
          "completion_rate_excellent": 40,
          "completion_rate_good": 25,
          "share_rate_excellent": 5,
          "share_rate_good": 2
        },
        "active_metrics_for_judge": ["play_count", "completion_rate", "share_count", "like_count"],
        "logic_description": "第一步：播放量是否突破300。第二步：完播率>40%为优质，>25%为合格。第三步：转发率（转发/播放）>5%为优质，>2%为合格。综合判定信号灯。"
      }
    }
  ],
  "signal_mapping": {
    "green": {
      "label": "🟢 绿灯",
      "description": "内容极佳，完美适配平台算法",
      "default_action": "全力加码",
      "task_templates": [
        "立即复制这个选题，连续发布5-7条同系列内容",
        "调整发布时间，测试早/中/晚不同时段数据表现",
        "将该内容同步分发到矩阵的其他账号（差异化翻拍）"
      ]
    },
    "yellow": {
      "label": "🟡 黄灯",
      "description": "内容合格但存在优化空间，需调整细节",
      "default_action": "优化迭代",
      "task_templates": [
        "优化开头前3秒，加入更强钩子",
        "调整视频节奏，删减冗余片段",
        "更换封面标题，测试点击率",
        "如果是小红书，尝试将视频脚本转为图文形式"
      ]
    },
    "red": {
      "label": "🔴 红灯",
      "description": "未突破初始流量池，形式或定位严重不符",
      "default_action": "果断放弃/推翻重来",
      "task_templates": [
        "放弃该选题，更换全新内容方向",
        "检查账号标签是否混乱，发布3条垂直内容重新定调",
        "更换内容形式（如口播改为录屏/图文改为视频）",
        "绝对不要投流加热，数据已证明不被平台接受"
      ]
    }
  },
  "content_formats": {
    "douyin": {
      "preference": "竖屏快节奏、前3秒强钩子、BGM卡点",
      "suggestions": "爆款结构：开头痛点+中间干货+结尾引导关注"
    },
    "xiaohongshu": {
      "preference": "图文或慢节奏口播视频、封面精致、清单体标题",
      "suggestions": "标题带'保姆级/教程/避坑/清单'等关键词，封面用大字报"
    },
    "wechat_video": {
      "preference": "横竖屏皆可、节奏放缓、社交属性强、利他性内容",
      "suggestions": "封面用红底黄字大字报，口播增加'转发给需要的朋友'引导"
    }
  }
}
```

---

## 📦 交付物二：核心判定逻辑（Python 伪代码）

这是后端脚本 `core_judge.py` 的核心函数，展示了**数据清洗 → 规则匹配 → AI 调用**的完整流程。

```python
import json
import re
from openai import OpenAI  # 假设使用 OpenAI API

# 1. 加载知识库
with open('rules.json', 'r', encoding='utf-8') as f:
    KNOWLEDGE_BASE = json.load(f)

def get_platform_config(platform_id):
    """根据平台ID获取对应配置"""
    for p in KNOWLEDGE_BASE['platforms']:
        if p['platform_id'] == platform_id:
            return p
    return None

def clean_data_by_platform(raw_data, platform_id):
    """
    数据清洗：只保留该平台 active_metrics_for_judge 中指定的字段
    raw_data 示例: {"play_count": 600, "completion_rate": 45, "like_count": 30, "collection_count": 10}
    """
    config = get_platform_config(platform_id)
    active_keys = config['judge_rules']['active_metrics_for_judge']
    cleaned = {key: raw_data.get(key) for key in active_keys if raw_data.get(key) is not None}
    return cleaned

def build_prompt(platform_id, cleaned_data):
    """
    构造发送给大模型的 Prompt
    """
    config = get_platform_config(platform_id)
    
    # 从知识库读取规则描述和阈值
    logic_desc = config['judge_rules']['logic_description']
    thresholds = json.dumps(config['judge_rules']['thresholds'], ensure_ascii=False)
    platform_name = config['name']
    
    prompt = f"""
你是一个专业的短视频/新媒体运营数据分析师。请根据以下规则，对一条在【{platform_name}】平台发布的作品数据进行诊断。

【判定规则】
{logic_desc}

【具体阈值基准】
{thresholds}

【用户输入的实际数据】
{json.dumps(cleaned_data, ensure_ascii=False)}

请严格按照以下步骤进行分析：
1. 首先判断各项指标是否突破了初始流量池门槛。
2. 然后根据核心指标（如完播率、收藏/点赞比等）评估内容质量。
3. 综合判定信号灯：绿灯（优秀）、黄灯（合格但需优化）、红灯（不合格）。

【输出要求】
你必须仅返回一个合法的 JSON 对象，不要包含任何解释性文字。
JSON 必须包含以下字段：
- "signal": "green" 或 "yellow" 或 "red"
- "conclusion": 简短的中文结论（10字以内）
- "reason": 详细的分析原因（50字以内）
- "platform": "{platform_id}"

示例输出格式：
{{"signal": "green", "conclusion": "内容极佳，强烈推荐", "reason": "完播率45%远超30%基准，播放量600突破初始池，互动率优秀", "platform": "douyin"}}
"""
    return prompt

def call_ai_judge(prompt):
    """调用大模型 API 进行判定"""
    client = OpenAI(
        api_key="YOUR_API_KEY",  # 替换为你的 API Key
        base_url="https://api.openai.com/v1"  # 或国内代理地址
    )
    
    response = client.chat.completions.create(
        model="gpt-4o-mini",  # 或 "gpt-3.5-turbo"
        messages=[
            {"role": "system", "content": "你是一个严谨的数据分析专家，必须严格遵守输出格式要求。"},
            {"role": "user", "content": prompt}
        ],
        temperature=0.1,  # 降低随机性，保证判定稳定
        response_format={"type": "json_object"}  # 强制 JSON 输出（OpenAI 新版本支持）
    )
    
    return json.loads(response.choices[0].message.content)

def get_task_list(signal):
    """根据信号灯从知识库获取任务清单"""
    mapping = KNOWLEDGE_BASE['signal_mapping']
    return {
        "action": mapping[signal]['default_action'],
        "tasks": mapping[signal]['task_templates']
    }

def main(raw_data, platform_id):
    """
    主流程：外部调用入口
    raw_data: 用户输入的原始数据字典
    platform_id: 'douyin' / 'xiaohongshu' / 'wechat_video'
    """
    # 1. 数据清洗
    cleaned = clean_data_by_platform(raw_data, platform_id)
    
    # 2. 构造 Prompt
    prompt = build_prompt(platform_id, cleaned)
    
    # 3. 调用 AI
    result = call_ai_judge(prompt)
    
    # 4. 获取任务清单
    signal = result['signal']
    task_info = get_task_list(signal)
    
    # 5. 组装最终输出
    final_output = {
        "platform": platform_id,
        "signal": task_info['label'] if task_info else signal,
        "conclusion": result['conclusion'],
        "reason": result['reason'],
        "action": task_info['action'],
        "tasks": task_info['tasks'],
        "raw_data": raw_data,  # 保留原始输入备查
        "cleaned_data": cleaned  # 保留清洗后数据备查
    }
    
    return final_output

# -------- 测试示例 --------
if __name__ == "__main__":
    # 模拟一条抖音数据
    test_data = {
        "play_count": 600,
        "completion_rate": 45,
        "like_count": 30,
        "comment_count": 5,
        "collection_count": 10  # 抖音不启用，会被清洗掉
    }
    
    result = main(test_data, "douyin")
    print(json.dumps(result, ensure_ascii=False, indent=2))
```

---

## 📦 交付物三：V1.0 开发任务清单（按优先级）

| 优先级 | 任务编号 | 任务名称           | 具体内容                                                     | 预估工时 | 依赖         |
| :----: | :------- | :----------------- | :----------------------------------------------------------- | :------- | :----------- |
| **P0** | T-001    | 环境搭建           | 安装 Python 3.10+，创建虚拟环境，安装 `openai`, `flask`（或 `streamlit`）, `requests` | 0.5天    | 无           |
| **P0** | T-002    | 规则配置文件       | 创建 `rules.json`，完整录入三个平台的字段配置、判定基准、策略映射（**可直接用交付物一**） | 0.5天    | 无           |
| **P0** | T-003    | 核心判定引擎       | 实现 `core_judge.py`，包含数据清洗函数、Prompt构造、AI调用、结果解析（**可直接用交付物二的代码框架**） | 1天      | T-001, T-002 |
| **P0** | T-004    | AI接口连通测试     | 申请 API Key（OpenAI 或国内模型），测试 `call_ai_judge` 能否正常返回 JSON | 0.5天    | T-003        |
| **P1** | T-005    | 简易命令行交互     | 实现 `cli.py`，允许用户在命令行输入平台和数据，调用 `main()` 并打印结果表格 | 0.5天    | T-004        |
| **P1** | T-006    | Web界面 - 平台选择 | 使用 Streamlit 搭建首页，下拉框选择平台，动态渲染对应字段输入框 | 1天      | T-005        |
| **P1** | T-007    | Web界面 - 结果展示 | 将 `main()` 返回的 JSON 渲染为可视化表格（含信号灯、结论、原因、任务清单） | 1天      | T-006        |
| **P2** | T-008    | 批量录入功能       | 允许用户一次性粘贴多条作品数据（CSV格式），批量调用 `main()`，输出汇总表格 | 1.5天    | T-007        |
| **P2** | T-009    | 数据持久化         | 将每次判定记录保存为本地 SQLite 数据库或 CSV 文件，支持历史查询 | 1天      | T-008        |
| **P3** | T-010    | 规则可视化配置     | 在 Web 界面增加后台管理页，允许用户直接修改 `rules.json` 中的阈值和策略（不用改代码） | 2天      | T-009        |

---

## 🚀 执行建议

1. **今天可以开始做的**：复制交付物一的 `rules.json` 和交付物二的 Python 代码，申请一个 OpenAI API Key（或国内 DeepSeek/智谱的 Key），先在命令行跑通一次判定。
2. **本周目标**：完成 T-001 ~ T-007，得到一个可以在浏览器打开的 Streamlit Web 界面，单条作品判定全流程跑通。
3. **下周目标**：完成 T-008 ~ T-009，支持批量处理和数据记录。

如果你在开发过程中遇到具体问题（比如 API 返回格式解析失败、Streamlit 动态表单渲染逻辑等），随时可以问我。现在就可以开始动手写 `test_ai.py` 测试 API 连通性了！😎

