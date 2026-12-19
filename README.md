<p align="center">
  <img src="logo.png" width="140" height="140" alt="LLM 输出美化插件 Logo">
</p>

# AstrBot LLM 输出美化

`astrbot_plugin_output_beautifier` 是一个在 LLM 回复发送前做轻量文本美化的 AstrBot 插件。

它解决的是：模型明明能写出结构清晰的内容，但发到 QQ 等纯文本聊天里却变成一整段带 `**`、`###`、英文直引号和半角标点的长文。插件会把它变得更容易阅读：

- 自定义词语替换（例如所有 LLM 输出里的“你” → “主人”）
- 更细的自动分段发送长回复
- `"..."` → `“...”`，`...` → `……`
- 中文语境中的半角标点、括号转全角
- 可选清理 Markdown 标记，把链接变成可点的“文字（URL）”
- 代码块、URL、HTML 标签不会被改坏

> 当前版本：1.1.4
>
> 适用 AstrBot：`>=4.30.0,<5`
>
> 只处理 LLM 输出，不注册聊天指令，不修改用户输入。

## 效果示例

### 文字美化

输入（LLM 原始输出）：

```text
**今日总结**

今天群里主要在聊"订阅转换",大家讨论得很热闹...

### 注意事项
- 不要泄露 token
- 链接要保密
```

美化后：

```text
今日总结

今天群里主要在聊“订阅转换”，大家讨论得很热闹……

注意事项
- 不要泄露 token
- 链接要保密
```

### 自动分段

长回复会按空行/标题/句子拆成多条消息发送，例如：

```text
第一段内容比较短。

第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。
```

会分成两条：

```text
消息 1：第一段内容比较短。
```

```text
消息 2：第二段内容也比较短，但是两段加起来超过六十字了吧？这样应该会被分成两条消息发送出去，看起来更舒服。
```

## 功能

### 1. 自动分段输出

规则（按顺序）：

1. 回复总字数小于 `split_min_total_chars`（默认 60）时保持一条，不打扰短回复；
2. 优先按**空行**切分段落；**默认每个段落独立成条**，不再把“第一段/标题/引导语”自动粘到下一段；
   - 如果觉得标题/引导语单独一条太碎，可开启 `merge_short_headings` 恢复旧的“短标题跟随下一段”行为；
3. 段落长度 ≤ `split_target_chars`（默认 80）时直接作为一条；
4. 段落过长时按 `。！？!?…` 和换行拆成句子；
5. 单句仍然超过目标长度时，优先在 `，,；;、：` 等位置拆开（不会从中间硬切词语）；
6. 代码块、行内代码、URL 作为整体保护，不会被从中间切开；
7. 最多拆成 `split_max_segments` 条（默认 8），超过时合并最短的相邻分段；
8. 分段之间使用**按字数的随机间隔**（默认开启 `split_delay_by_chars`）：
   - 每发完一段，按**刚发出的那一段字数**计算等待时间：
     `等待 ≈ 上一段字数 × 每字随机间隔`
   - 每字间隔在 `split_delay_per_char_min_ms`～`split_delay_per_char_max_ms`（默认 40–100ms/字）之间随机取；
   - 再限制到 `split_delay_min_ms`～`split_delay_max_ms`（默认 1000–30000ms）内，即最短 1 秒、最长 30 秒；
   - 每次发送都会重新随机取数，所以长段落等得更久、短段落等得更短，也不会每次完全一样；
   - 例：上一段 60 字 → 约 2.4–6 秒；100 字 → 约 4–10 秒；150 字 → 约 6–15 秒；200 字 → 8–20 秒；
   - 如果关闭 `split_delay_by_chars`，则退化为直接在 `[split_delay_min_ms, split_delay_max_ms]` 内随机；
   - 可配置上限为 60000ms（60 秒）。

这样，像下面这种“第一段介绍 + 第二段长解释”的输出：

```text
喵~“325”是《明日方舟》圈的翻车梗喵🐱

出处：2024年3月11日，主播参加“仙术杯”第五届（集成战略肉鸽比赛），结算只有325分喵。
```

会分成：

```text
消息 1：喵~“325”是《明日方舟》圈的翻车梗喵🐱
```

```text
消息 2：出处：2024年3月11日，主播参加“仙术杯”第五届（集成战略肉鸽比赛），结算只有325分喵。
```

如果第二段更长（例如补充了“低得离谱”“于是成了梗”等解释），会继续按句子/逗号拆分；短句和代码块不会被无意义地拆成碎渣。

发送方式：前 N-1 段通过 AstrBot 的 `context.send_message` 发送，最后一段保留在 `result.chain` 中，由 AstrBot 正常发送流程发出。

### 2. 引号转换

- 英文直双引号 `"hello"` → 中文弯引号 `“hello”`；
- 可选单引号 `'hello'` → `‘hello’`（默认关闭，避免误伤 `don't` 等英文缩写）；
- 代码块、行内代码、URL、HTML 标签中的引号不会被转换；
- 引号按出现顺序成对转换；数量为奇数时最后一个直引号保留原样。

### 3. 省略号与标点规范化

- `...`、`......`、`。。。` → `……`；
- 中文语境中的 `, . ! ? : ;` 和括号转全角：
  - `你好,世界!` → `你好，世界！`
  - `这是(测试)` → `这是（测试）`
- 清理中文标点前后多余空格；
- 保护小数、版本号、时间、数字逗号、URL 与代码：
  - `版本 1.2.3，时间 12:30，价格 1,000 元.` → `版本 1.2.3，时间 12:30，价格 1,000 元。`

### 4. Markdown 清理（可选，默认开启）

纯文本聊天平台不渲染 Markdown，原始标记往往显得杂乱。插件默认：

- 去掉粗体 `**文字**` / `__文字__` → `文字`
- 去掉斜体 `*文字*` / `_文字_` → `文字`
- 去掉删除线 `~~文字~~` → `文字`
- 去掉标题标记 `### 标题` → `标题`
- 去掉行内代码反引号 `` `code` `` → `code`
- 把链接 `[文字](https://example.com)` → `文字（https://example.com）`
- **保留**代码块（` ``` `）、列表 `-`/`1.` 标记、引用块、表格结构；代码块和 URL 内部不做任何改写

如果目标平台原生支持 Markdown（或不想改变 Markdown 结构），可在配置中关闭 `clean_markdown`。

### 5. 自定义词语替换

可以在 WebUI 的 **文本替换规则** 中指定“所有 LLM 输出中的某个词 → 另一个词”。默认有一条规则：

| 字段 | 值 |
|---|---|
| 查找文本（find） | `你` |
| 替换为（replace） | `主人` |

也就是说所有可见文本中的“你”会替换成“主人”；例如：

```text
你好，今天过得怎么样？
```

→

```text
主人好，今天过得怎么样？
```

配置界面使用 **模板列表（template_list）**：

- 点击 **＋ 添加条目** 新增规则；
- 每条规则包含「查找文本（find）」和「替换为（replace）」；
- 替换为留空表示删除查找文本；
- 支持 `\n`（换行）、`\t`（制表符）、`\s`（空格）转义；
- 规则按列表顺序依次执行；
- 区分大小写，按**字面量**替换，不支持正则。

示例（WebUI 中添加两条）：

```text
查找文本：你      替换为：主人
查找文本：我      替换为：本喵
```

规则特性：

- 替换在段落分段之前执行，因此可以用 `\n` 制造新的段落/拆分点；
- **不替换**代码块、行内代码、URL、HTML 标签中的内容；
- 替换发生在 Markdown 清理之后、引号/标点美化之前，因此替换目标里的直引号等也会被继续美化；
- 按顺序执行可能形成链式替换（`你=主人` 后接 `主人=大人` 会把“你”最终变成“大人”），请自行检查顺序；
- 可用 `replace_enabled` 一键关闭；清空规则列表也会取消所有替换。

> 兼容旧版文本规则：如果你之前的配置里还是 `你=主人` 这样的字符串，插件仍能识别并在下次保存配置时按新版控件迁移。新配置请直接使用 WebUI 的模板列表。

### 6. 安全边界

- 不访问网络、不读写文件、不持久化内容；
- 不记录回复正文到日志；
- 不注册命令，不主动发起对话；
- 只处理 AstrBot 的输出结果，不触碰用户输入；
- 遇到带 `At`、`Reply`、图片、卡片等非纯文本链时，只做文字美化，不拆分链，避免组件顺序错乱；
- 流式输出（streaming）直接跳过；
- 处理失败时不会中断消息发送，异常只记录类型与信息，不记录正文。

## 安装

### 方式一：放入插件目录

将整个 `astrbot_plugin_output_beautifier` 目录放入 AstrBot 的 `data/plugins/`：

```text
<AstrBot>/data/plugins/astrbot_plugin_output_beautifier/
├── main.py
├── formatter.py
├── metadata.yaml
├── _conf_schema.json
├── __init__.py
├── requirements.txt
├── logo.png
└── README.md
```

然后在 AstrBot WebUI → 插件 页面重载。**重载插件不需要重启 AstrBot 进程**。

### 方式二：上传 ZIP

将本仓库打包为 ZIP（根目录直接包含 `main.py`、`formatter.py`、`metadata.yaml` 等），在 AstrBot WebUI 插件页上传并重载。

### 方式三：从 GitHub 克隆

```bash
cd <AstrBot>/data/plugins
git clone https://github.com/BYGLY/astrbot_plugin_output_beautifier.git
```

然后在 WebUI 重载插件。

### 依赖

- AstrBot `>=4.30.0,<5`
- 无第三方 Python 依赖（仅使用标准库与 AstrBot 自带环境）。

## 配置

进入 AstrBot WebUI → 插件 → **LLM 输出美化** → 配置。

| 配置 | 默认 | 说明 |
|---|---|---|
| `enabled` | 开 | 插件总开关 |
| `only_llm` | 开 | 只美化 LLM 回复；关闭后会处理所有插件/指令的文本结果 |
| `replace_enabled` | 开 | 启用自定义词语替换 |
| `replace_rules` | `你` → `主人` | 文本替换规则（template_list）：查找文本 / 替换为；留空替换为表示删除；支持 `\n` `\t` `\s` 转义；按顺序字面量替换；代码/URL/HTML 不替换 |
| `clean_markdown` | 开 | 清理粗体/斜体/标题/行内代码反引号，并转换 Markdown 链接 |
| `convert_quotes` | 开 | 英文直双引号 → 中文弯引号 |
| `convert_single_quotes` | 关 | 英文单引号 → 中文单引号；默认关闭避免误伤缩写 |
| `convert_ellipsis` | 开 | `...` / `。。。` → `……` |
| `normalize_punctuation` | 开 | 中文语境标点/括号全角化，清理中文标点空格 |
| `normalize_whitespace` | 开 | 清理行尾空格、多余空行和首尾空白 |
| `split_enabled` | 开 | 自动分段发送长回复 |
| `split_paragraphs` | 开 | 优先按空行分段；默认每段独立成条；关闭后只按句子/换行拆分 |
| `merge_short_headings` | 关 | 把短标题/引导语和下一段合并（旧行为）；默认关闭 |
| `split_min_total_chars` | `60` | 少于该字符数不自动分段 |
| `split_target_chars` | `80` | 每个分段的目标字符数；超长单句优先在逗号/分号处拆 |
| `split_max_segments` | `8` | 一次回复最多拆成几条消息 |
| `split_delay_by_chars` | 开 | 按上一段字数随机间隔；关闭后直接在最短/最长间隔内随机 |
| `split_delay_per_char_min_ms` | `40` | 每字最小间隔（毫秒）；60 字 × 40–100ms ≈ 2.4–6 秒 |
| `split_delay_per_char_max_ms` | `100` | 每字最大间隔（毫秒）；每次发送重新取每字随机数 |
| `split_delay_min_ms` | `1000` | 随机间隔下限/保底（毫秒）；关闭按字数后作为固定区间最小值；范围 0–60000 |
| `split_delay_max_ms` | `30000` | 随机间隔上限/封顶（毫秒）；范围 0–60000；与最小值相等时为固定间隔 |

## 与其它输出插件的兼容性

AstrBot 的 `on_decorating_result` 会被多个插件依次调用。本插件以 `priority=5` 注册，并在结果上标记 `_output_beautifier_done` 防止重复处理。

如果你同时使用以下插件/功能，请注意只保留一种分段策略，避免重复拆段：

- AstrBot 内置的「分段回复」（`platform_settings.segmented_reply`）
- `astrbot_plugin_splitter`（对话分段Pro）
- `astrbot_plugin_outputpro` 的分段功能
- 其它实现 `on_decorating_result` 或自行发送消息的插件

推荐：

- 用本插件负责**分段 + 美化**，关闭内置分段和 splitter 的分段；
- 或者只用本插件的**美化**，关闭 `split_enabled`，保留你原有的分段插件。

另外，自动分段时前 N-1 段由本插件通过 `context.send_message` 直接发送，因此 AstrBot 的引用回复/回复前缀/TTS/文转图等“最终结果处理”主要作用于最后一段。如果你需要每条分段都带引用，请考虑关闭本插件的 `split_enabled`，交给已有的分段插件。

## 兼容性与限制

- 自动分段要求 LLM 结果只有一个 `Plain` 文本组件；带 `At`/`Reply`/图片/卡片时只做美化，不拆分；
- 流式输出（streaming）跳过本插件；
- 代码块、行内代码、URL 作为不可拆单元：如果它们本身超过 `split_target_chars`，对应分段会超过目标长度，但不会被切开；
- Markdown 清理只处理常见标记，复杂嵌套/表格/自定义语法可能保持原样；表格内容不会被删除，但行列宽度不会自动对齐；
- 引号转换按成对出现处理，奇数个直引号时最后一个保留原样；英文缩写不会被误转（单引号默认关闭更保险）；
- 标点规范化只处理直接相邻中文的 ASCII 标点，不会转换纯英文句子中的标点；
- 本插件只改变展示格式，不改变 LLM 的内容、事实或链接目标；
- 不同平台对连续消息的频率/引用限制不同，可通过 `split_delay_min_ms`、`split_delay_max_ms`、`split_target_chars`、`split_max_segments` 或关闭 `split_enabled` 调整。

## 开发与测试

仓库内置单元测试，不需要安装 AstrBot：

```bash
python -m unittest discover -s tests -v
```

测试覆盖（当前共 76 项）：

- `formatter.py`：引号、省略号、中文标点、数字/时间/URL/代码保护、Markdown 清理、链接转换、空白处理；
- 自定义替换：template_list（find/replace）、旧版文本格式兼容、`\n`/`\t`/`\s` 转义、多规则顺序、替换目标继续美化、代码/URL 保护、关闭开关；
- 分段：短回复不拆、每段独立成条、旧标题合并开关、长段落句子拆分、超长单句逗号拆分、代码块不拆、URL 不拆、最大分段合并、关闭分段、选项规范化；
- 随机延迟：按字数缩放（不同字数区间、保底/封顶、每字随机）、固定区间模式、min=max 固定间隔、大范围（最长 60 秒）、旧版 `split_delay_ms` 兼容；
- `main.py` 输出钩子：短文本美化、长文本分段发送、自定义替换、按条随机等待、只处理 LLM、流式跳过、非 Plain 链、发送失败回退、无 context 回退、幂等、关闭开关。

### 项目结构

```text
astrbot_plugin_output_beautifier/
├── .github/workflows/ci.yml   # GitHub Actions：语法检查 + 单元测试 + 元数据校验
├── .gitignore
├── .gitattributes
├── CHANGELOG.md
├── LICENSE                    # MIT
├── README.md
├── SECURITY.md
├── __init__.py
├── _conf_schema.json          # AstrBot 插件配置 Schema
├── formatter.py               # 纯函数：文本美化与分段
├── logo.png                   # 插件 Logo
├── main.py                    # AstrBot 输出钩子
├── metadata.yaml              # AstrBot 插件元数据
├── requirements.txt           # 无第三方依赖
└── tests/
    ├── test_formatter.py
    └── test_plugin.py
```

## 更新日志

见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

[MIT](LICENSE)

## 免责声明

本插件仅做文本格式美化，不改变 LLM 输出含义，也不对模型生成内容的正确性、合法性或适当性负责。使用前请确认输出内容符合所在平台规则与适用法律。
